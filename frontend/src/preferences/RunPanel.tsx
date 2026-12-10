import { useCallback, useEffect, useRef, useState } from "react";
import { afterMutation, useQuery } from "../data/query";
import { ApiError, api } from "../api";
import { CollapsibleSection } from "../ui/CollapsibleSection";
import { ProgressIndicator } from "../ui/ProgressIndicator";
import { LABELS } from "../workflow/stages";
import type { Position, Run, SolverRules } from "./types";
import { useSchedule } from "./useSchedule";

interface Props {
  pollMs: number;
  playerLabel: (id: number) => string;
  positions: Position[];
  onComplete?: () => void;
  onRunStart?: () => void;
  showExplanation?: boolean;
  runButtonVariant?: "primary" | "secondary";
  planGameweek?: number | null;
  // An expired Snapshot can refresh automatically after the scheduler checks its Gameweek.
  autoStartGameweek?: number | null;
}

// Start a Run on demand and show where the latest one stands: its explanation, the solver rules
// the Preferences became, any notices, or the failure with the manual fallback.
export function RunPanel({ pollMs, playerLabel, positions, onComplete, onRunStart, showExplanation = true, runButtonVariant = "primary", planGameweek, autoStartGameweek }: Props) {
  const schedule = useSchedule();
  const latest = useQuery<Run>("/runs/latest");
  // A Run started here, or running when the panel opened, is followed by its id.
  const [followId, setFollowId] = useState<string | null>(null);
  const [started, setStarted] = useState<Run | null>(null);
  const [polling, setPolling] = useState(false);
  const followed = useQuery<Run>(followId ? `/runs/${followId}` : null, { poll: polling ? pollMs : undefined });
  const [startError, setError] = useState<string | null>(null);
  const activeRunId = useRef<string | null>(null);
  const noRun = latest.error instanceof ApiError && latest.error.status === 404;
  const run: Run | null | undefined = followId
    ? followed.data ?? started ?? latest.data
    : latest.data ?? (noRun ? null : undefined);
  const error = startError ?? (followId ? followed.error?.message : !noRun ? latest.error?.message : undefined) ?? null;

  useEffect(() => {
    const current = latest.data;
    if (current?.status === "running" && followId === null) {
      activeRunId.current = current.run_id;
      setFollowId(current.run_id);
    }
  }, [latest.data, followId]);
  useEffect(() => setPolling(followId !== null && (followed.data ?? started)?.status === "running"), [followId, followed.data, started]);

  useEffect(() => {
    if (run?.status === "done" && run.run_id === activeRunId.current) {
      activeRunId.current = null;
      onComplete?.();
    }
  }, [run?.run_id, run?.status, onComplete]);

  const autoStarted = useRef(false);
  const start = useCallback(async () => {
    autoStarted.current = true;
    setError(null);
    try {
      const { run_id } = await api<{ run_id: string }>("/runs", { method: "POST" });
      activeRunId.current = run_id;
      void afterMutation("continue");
      onRunStart?.();
      setStarted({ run_id, status: "running", started_at: new Date().toISOString(), gameweek: null, plan: null, rules: null, explanation: null, notices: [], lessons_applied: [], failure: null, llm_calls: 0, finished_at: null, elapsed_s: null, progress: { stage: "fetch data", context: "Getting the latest FPL data and your team.", percent: 0, state: "running" } });
      setFollowId(run_id);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [onRunStart]);

  useEffect(() => {
    if (schedule?.missed_gameweek === autoStartGameweek && autoStartGameweek != null) {
      autoStarted.current = true;
    }
    if (
      !autoStarted.current && autoStartGameweek != null &&
      schedule?.checked_gameweek === autoStartGameweek && schedule.missed_gameweek === null &&
      run !== undefined && run?.gameweek !== autoStartGameweek &&
      run?.status !== "running" && run?.status !== "paused"
    ) void start();
  }, [autoStartGameweek, run, schedule, start]);

  const running = run?.status === "running";
  const missedGameweek = schedule?.missed_gameweek;
  const offerStart = missedGameweek != null && run?.status !== "paused" && !running;
  return (
    <section className="run-panel" aria-labelledby="run-heading">
      <div className="run-head">
        <h2 id="run-heading">Recommendation run</h2>
        <button type="button" className={`button-${runButtonVariant}`} onClick={() => void start()} disabled={running}>
          {running ? "Running…" : offerStart ? "Start now" : run?.status === "failed" ? "Retry run" : "Run now"}
        </button>
      </div>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {offerStart && <p role="status">The scheduled Run for Gameweek {missedGameweek} was missed while the app was stopped.</p>}
      {!run && !error && !offerStart && <p className="hint">No run yet. Save your preferences, then run.</p>}
      {running && run.progress && <ProgressIndicator progress={run.progress} />}
      {run?.status === "done" && run.gameweek === planGameweek && (
        <p className="hint">This Plan was produced by a Run at <time dateTime={run.started_at}>{formatRunTime(run.started_at)}</time>.</p>
      )}
      {run?.status === "done" && planGameweek !== undefined && run.gameweek !== planGameweek && (
        <p className="hint">The latest Run was for Gameweek {run.gameweek ?? "unknown"}. Run again for Gameweek {planGameweek} before approving this Plan.</p>
       )}
      {run?.failure && <div role="alert" className="failure"><strong>The run failed at the {run.failure.stage} step.</strong><p>{run.failure.message}</p><p>{run.failure.manual_fallback.text} <a href={run.failure.manual_fallback.url} target="_blank" rel="noreferrer">Open FPL transfers</a></p></div>}
      {run?.status === "done" && <a className="button-secondary" href="/?stage=plan">Open the proposed Plan</a>}
      {run && <CollapsibleSection id="run-panel-details" title="Run details" defaultOpen={false}>
        <RunDetails run={run} playerLabel={playerLabel} positions={positions} showExplanation={showExplanation} />
      </CollapsibleSection>}
    </section>
  );
}

function formatRunTime(value: string): string {
  return new Date(value).toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" });
}

// A Run paused after Approval is waiting for Apply's FPL read-back.
function pausedLabel(run: Run): string {
  const stage = run.approved ? "apply" : run.stage;
  return stage ? `Paused at ${LABELS[stage]}` : "Paused";
}

export function RunDetails({ run, playerLabel, positions, showExplanation }: { run: Run; playerLabel: (id: number) => string; positions: Position[]; showExplanation: boolean }) {
  return (
    <div className={`run ${run.status}`}>
      <p className="meta">
        {run.status === "running" ? "Running" : run.status === "paused" ? pausedLabel(run) : run.status === "done" ? "Finished" : "Failed"}
        {run.gameweek ? ` · Gameweek ${run.gameweek}` : ""}
        {run.elapsed_s !== null ? ` · ${Math.round(run.elapsed_s)}s` : ""} · {run.llm_calls} LLM calls
      </p>
      {run.notices.length > 0 && (
        <ul className="notices">
          {run.notices.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}
      {showExplanation && run.explanation && (
        <div className="explanation">
          <h3>{run.explanation.source === "llm" ? "Why this Plan" : "Plan summary"}</h3>
          <p className="summary">{run.explanation.summary}</p>
          {run.explanation.risks.length > 0 && (
            <>
              <h4>Risks</h4>
              <ul>
                {run.explanation.risks.map((r) => (
                  <li key={r}>{r}</li>
                ))}
              </ul>
            </>
          )}
        </div>
      )}
      {run.rules && <RulesView id={run.run_id} rules={run.rules} playerLabel={playerLabel} positions={positions} />}
      {run.lessons_applied.length > 0 && <p className="hint">{run.lessons_applied.length === 1 ? "1 Lesson" : `${run.lessons_applied.length} Lessons`} used in these projections.</p>}
    </div>
  );
}

function RulesView({ id, rules, playerLabel, positions }: { id: string; rules: SolverRules } & Omit<Props, "pollMs">) {
  const posName = (id: string) => positions.find((p) => String(p.id) === id)?.name ?? `position ${id}`;
  const formation = Object.entries(rules.formation);
  return (
    <CollapsibleSection id={`solver-rules-${id}`} title="Solver rules used" defaultOpen={false}>
      <dl>
        <dt>Risk aversion</dt>
        <dd>{rules.risk_aversion}</dd>
        <dt>Hit margin</dt>
        <dd>{rules.hit_margin} points</dd>
        <dt>Max Hits</dt>
        <dd>{rules.max_hits}</dd>
        <dt>Banked free transfer worth</dt>
        <dd>{rules.free_transfer_value} points</dd>
        <dt>Horizon</dt>
        <dd>{rules.horizon} Gameweeks</dd>
        {formation.length > 0 && (
          <>
            <dt>Formation</dt>
            <dd>{formation.map(([p, [lo, hi]]) => `${posName(p)} ${lo}–${hi}`).join(", ")}</dd>
          </>
        )}
        {rules.locks.length > 0 && (
          <>
            <dt>Locks</dt>
            <dd>{rules.locks.map(playerLabel).join(", ")}</dd>
          </>
        )}
        {rules.bans.length > 0 && (
          <>
            <dt>Bans</dt>
            <dd>{rules.bans.map(playerLabel).join(", ")}</dd>
          </>
        )}
      </dl>
    </CollapsibleSection>
  );
}
