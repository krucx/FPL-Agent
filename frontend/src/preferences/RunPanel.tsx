import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, api } from "../api";
import { CollapsibleSection } from "../ui/CollapsibleSection";
import { ProgressIndicator } from "../ui/ProgressIndicator";
import type { Position, Run, SolverRules } from "./types";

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

type Schedule = { checked_gameweek: number | null; missed_gameweek: number | null };

// Start a Run on demand and show where the latest one stands: its explanation, the solver rules
// the Preferences became, any notices, or the failure with the manual fallback.
export function RunPanel({ pollMs, playerLabel, positions, onComplete, onRunStart, showExplanation = true, runButtonVariant = "primary", planGameweek, autoStartGameweek }: Props) {
  const [run, setRun] = useState<Run | null>();
  const [schedule, setSchedule] = useState<Schedule | null>(null);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const activeRunId = useRef<string | null>(null);

  const follow = useCallback(
    (runId: string) => {
      api<Run>(`/runs/${runId}`)
        .then((r) => {
          setRun(r);
          if (r.status === "running") timer.current = setTimeout(() => follow(runId), pollMs);
        })
        .catch((e: Error) => setError(e.message));
    },
    [pollMs],
  );

  const autoStarted = useRef(false);
  useEffect(() => {
    api<Run>("/runs/latest")
      .then((r) => {
        if (r.status === "running") activeRunId.current = r.run_id;
        setRun(r);
        if (r.status === "running") follow(r.run_id);
      })
      .catch((e) => {
        if (e instanceof ApiError && e.status === 404) {
          setRun(null);
        } else setError((e as Error).message);
      });
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, [follow]);

  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    async function checkSchedule() {
      try {
        const status = await api<Schedule>("/schedule");
        if (active) setSchedule(status);
      } catch {
        // A schedule lookup failure leaves manual start available.
      }
      if (active) timer = setTimeout(checkSchedule, 5000);
    }
    void checkSchedule();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, []);
  useEffect(() => {
    if (run?.status === "done" && run.run_id === activeRunId.current) {
      activeRunId.current = null;
      onComplete?.();
    }
  }, [run?.run_id, run?.status, onComplete]);

  const start = useCallback(async () => {
    autoStarted.current = true;
    setError(null);
    try {
      const { run_id } = await api<{ run_id: string }>("/runs", { method: "POST" });
      activeRunId.current = run_id;
      onRunStart?.();
      setRun({ run_id, status: "running", started_at: new Date().toISOString(), gameweek: null, plan: null, rules: null, explanation: null, notices: [], lessons_applied: [], failure: null, llm_calls: 0, finished_at: null, elapsed_s: null, progress: { stage: "fetch data", context: "Getting the latest FPL data and your team.", percent: 0, state: "running" } });
      follow(run_id);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [follow, onRunStart]);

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
      {run?.status === "done" && <a className="button-secondary" href="/">Open the proposed Plan</a>}
      {run && <CollapsibleSection id="run-panel-details" title="Run details" defaultOpen={false}>
        <RunDetails run={run} playerLabel={playerLabel} positions={positions} showExplanation={showExplanation} />
      </CollapsibleSection>}
    </section>
  );
}

function formatRunTime(value: string): string {
  return new Date(value).toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" });
}

function RunDetails({ run, playerLabel, positions, showExplanation }: { run: Run; playerLabel: (id: number) => string; positions: Position[]; showExplanation: boolean }) {
  return (
    <div className={`run ${run.status}`}>
      <p className="meta">
        {run.status === "running" ? "Running" : run.status === "paused" ? "Shortlist ready" : run.status === "done" ? "Finished" : "Failed"}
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
      {run.lessons_applied.length > 0 && <p className="hint">Lessons applied: {run.lessons_applied.join(", ")}</p>}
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
