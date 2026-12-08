import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, api } from "../api";
import { clearReviewMemoryCache } from "../review/ReviewPage";
import type { Options, Run } from "../preferences/types";
import type { RetroState } from "./stages";

export interface RunRecord extends Run {
  outcome?: { actual_points?: number } | null;
  trace_url: string | null;
}

const POLL_MS = 2000;
const NO_OPTIONS: Options = { gameweek: null, positions: [] };
// Reading the options can wait on FPL, so a return to the Workflow shows the last answer first.
let cachedOptions: Options | null = null;
export function clearWorkflowCache() { cachedOptions = null; }

// What the stage map needs: the current Gameweek, the latest Run and the saved history.
export function useWorkflow(refreshKey: string, watchChanges: boolean) {
  const [options, setOptions] = useState<Options>(cachedOptions ?? NO_OPTIONS);
  const [latest, setLatest] = useState<Run | null>(null);
  const [runs, setRuns] = useState<RunRecord[] | null>(null);
  const [retrospectives, setRetrospectives] = useState<Record<number, RetroState>>({});
  const [ready, setReady] = useState({ options: cachedOptions !== null, latest: false });
  // Bumped when a Run finishes, so the open Plan is read again.
  const [finished, setFinished] = useState(0);
  const previous = useRef<Run | null>(null);
  const requested = useRef(0);
  const received = useRef(0);

  const refresh = useCallback(async () => {
    const request = ++requested.current;
    await api<Run>("/runs/latest")
      .then((run) => {
        if (request < received.current) return;
        received.current = request;
        const before = previous.current;
        previous.current = run;
        if (before && run.status === "done" && (before.run_id !== run.run_id || before.status !== "done")) {
          clearReviewMemoryCache();
          setFinished((value) => value + 1);
        }
        setLatest(run);
      })
      .catch((e: unknown) => {
        if (request < received.current || !(e instanceof ApiError && e.status === 404)) return;
        received.current = request;
        previous.current = null;
        setLatest(null);
      })
      .finally(() => setReady((value) => ({ ...value, latest: true })));
  }, []);

  const refreshRetrospectives = useCallback(() => {
    void api<{ retrospectives: { gameweek: number; reviewed_at?: string | null }[] }>("/retrospectives")
      .then((value) => setRetrospectives(Object.fromEntries(value.retrospectives.map((item) => [item.gameweek, item.reviewed_at ? "done" : "review"]))))
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    void api<Options>("/preferences/options").then((value) => { cachedOptions = value; setOptions(value); }).catch(() => undefined).finally(() => setReady((value) => ({ ...value, options: true })));
  }, []);
  useEffect(() => {
    refresh();
    void api<RunRecord[]>("/runs?limit=500").then(setRuns).catch(() => setRuns([]));
    refreshRetrospectives();
  }, [refresh, refreshRetrospectives, refreshKey]);
  // Approval and Apply may finish after the page is reloaded, even with the Plan already done.
  const awaitingApply = latest?.approved && latest.apply_outcome?.phase !== "verified";
  const pollLatest = latest?.status === "running" || watchChanges || awaitingApply;
  useEffect(() => {
    if (!pollLatest) return;
    let disposed = false;
    let timer: number;
    async function poll() {
      await refresh();
      if (!disposed) timer = window.setTimeout(poll, POLL_MS);
    }
    timer = window.setTimeout(poll, POLL_MS);
    return () => { disposed = true; window.clearTimeout(timer); };
  }, [pollLatest, refresh]);

  return { options, latest, runs, retrospectives, refreshRetrospectives, finished, refresh, ready: ready.options && ready.latest };
}
