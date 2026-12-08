import { useCallback, useEffect, useRef, useState } from "react";
import { invalidate, useQuery } from "../data/query";
import type { Options, Run } from "../preferences/types";
import type { RetroState } from "./stages";

export interface RunRecord extends Run {
  outcome?: { actual_points?: number } | null;
  trace_url: string | null;
}

const POLL_MS = 2000;
const NO_OPTIONS: Options = { gameweek: null, positions: [] };
type Retrospectives = { retrospectives: { gameweek: number; reviewed_at?: string | null }[] };

// What the stage map needs: the current Gameweek, the latest Run and the saved history. All of it
// comes from the shared data layer, so a return to the Workflow renders the saved copy at once.
export function useWorkflow(refreshKey: string, watchChanges: boolean) {
  const options = useQuery<Options>("/preferences/options");
  const runs = useQuery<RunRecord[]>("/runs?limit=500");
  const retros = useQuery<Retrospectives>("/retrospectives");
  const [pollLatest, setPollLatest] = useState(false);
  const latestQuery = useQuery<Run>("/runs/latest", { poll: pollLatest ? POLL_MS : undefined });
  const latest = latestQuery.data ?? null;

  // Approval and Apply may finish after the page is reloaded, even with the Plan already done.
  const awaitingApply = Boolean(latest?.approved && latest.apply_outcome?.phase !== "verified");
  const shouldPoll = latest?.status === "running" || watchChanges || awaitingApply;
  useEffect(() => setPollLatest(shouldPoll), [shouldPoll]);

  // Bumped when a Run finishes, so the open Plan is read again; its saved copy is out of date.
  const [finished, setFinished] = useState(0);
  const previous = useRef<Run | null>(latest);
  useEffect(() => {
    const before = previous.current;
    previous.current = latest;
    if (before && latest?.status === "done" && (before.run_id !== latest.run_id || before.status !== "done")) {
      void invalidate(["/review", "/apply"]);
      setFinished((value) => value + 1);
    }
  }, [latest]);

  const refreshLatest = latestQuery.refresh;
  const refresh = useCallback(async () => { await refreshLatest().catch(() => undefined); }, [refreshLatest]);
  const refreshRetro = retros.refresh;
  const refreshRetrospectives = useCallback(() => { void refreshRetro().catch(() => undefined); }, [refreshRetro]);

  // Moving between stages refreshes the stage map quietly; the first render already did.
  const shownKey = useRef(refreshKey);
  const refreshRuns = runs.refresh;
  useEffect(() => {
    if (shownKey.current === refreshKey) return;
    shownKey.current = refreshKey;
    for (const read of [refreshLatest, refreshRuns, refreshRetro]) void read().catch(() => undefined);
  }, [refreshKey, refreshLatest, refreshRuns, refreshRetro]);

  const retrospectives: Record<number, RetroState> = Object.fromEntries(
    (retros.data?.retrospectives ?? []).map((item) => [item.gameweek, item.reviewed_at ? "done" : "review"]),
  );
  return {
    options: options.data ?? NO_OPTIONS,
    latest,
    runs: runs.data ?? (runs.error ? [] : null),
    retrospectives,
    refreshRetrospectives,
    finished,
    refresh,
    ready: (options.data !== undefined || options.error !== undefined) && (latest !== null || latestQuery.error !== undefined),
  };
}
