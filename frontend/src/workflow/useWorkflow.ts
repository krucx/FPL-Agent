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
export function useWorkflow(refreshKey: string) {
  const [options, setOptions] = useState<Options>(cachedOptions ?? NO_OPTIONS);
  const [latest, setLatest] = useState<Run | null>(null);
  const [runs, setRuns] = useState<RunRecord[] | null>(null);
  const [retrospectives, setRetrospectives] = useState<Record<number, RetroState>>({});
  const [ready, setReady] = useState({ options: cachedOptions !== null, latest: false });
  // Bumped when a Run finishes, so the open Plan is read again.
  const [finished, setFinished] = useState(0);
  const previous = useRef<Run | null>(null);

  const refresh = useCallback(() => {
    void api<Run>("/runs/latest")
      .then((run) => {
        const before = previous.current;
        previous.current = run;
        if (before && run.status === "done" && (before.run_id !== run.run_id || before.status !== "done")) {
          clearReviewMemoryCache();
          setFinished((value) => value + 1);
        }
        setLatest(run);
      })
      .catch((e: unknown) => { if (e instanceof ApiError && e.status === 404) setLatest(null); })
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
  useEffect(() => {
    if (latest?.status !== "running") return;
    const timer = window.setTimeout(refresh, POLL_MS);
    return () => window.clearTimeout(timer);
  }, [latest, refresh]);

  return { options, latest, runs, retrospectives, refreshRetrospectives, finished, refresh, ready: ready.options && ready.latest };
}
