import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { afterMutation, RUN_CHANGED, runStillAt, useQuery } from "../data/query";
import { RunHistory } from "../history/RunHistory";
import { RunDetails } from "../preferences/RunPanel";
import type { DataSource, PlayersIndex, Position, Run } from "../preferences/types";
import { useSchedule } from "../preferences/useSchedule";
import { CollapsibleSection } from "../ui/CollapsibleSection";
import { ImageWarmupStatus } from "../ui/ImageWarmupStatus";
import { ProgressIndicator } from "../ui/ProgressIndicator";
import { BusyButton } from "../ui/ActionProgress";

const STATUS: Record<DataSource["status"], string> = { ok: "Ready", warning: "Warning", failed: "Unavailable", disabled: "Off", pending: "Not checked" };

// The first stage of every Run, started now or by the schedule: fetch FPL data and the squad,
// and show each source's status before Strategy.
export function DataStage({ gameweek, run, positions, onStarted, onChanged }: {
  gameweek: number | null; run: Run | null; positions: Position[]; onStarted: () => void; onChanged: () => void;
}) {
  const players = useQuery<PlayersIndex>("/players").data ?? null;
  const schedule = useSchedule();
  const [error, setError] = useState("");
  // The request that is starting work; the Run's own progress shows above once it runs.
  const [busy, setBusy] = useState<string | null>(null);
  const label = (id: number) => players?.players.find((player) => player.id === id)?.web_name ?? `player ${id}`;
  const active = run?.status === "running" || run?.status === "paused";
  const dataFailed = run?.status === "failed" && (run.stages?.data === "failed" || run.failure?.stage === "fetch");
  // Waiting for FPL sign-in, or for FPL itself; the progress card says which.
  const dataWaiting = run?.status === "paused" && run.stages?.data === "waiting";
  const missedSchedule = gameweek !== null && schedule?.missed_gameweek === gameweek && !active && !dataFailed;

  async function act(path: string, after: () => void) {
    setBusy(path); setError("");
    try {
      // Continue and Retry act on the Run the owner saw: read it again first.
      if (run && path !== "/runs" && !(await runStillAt(run))) { setError(RUN_CHANGED); return; }
      await api(path, { method: "POST" }); await afterMutation("continue"); after();
    }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(null); }
  }

  const sources = run?.sources ?? [];
  const warnings = sources.filter((source) => !source.required && source.status === "warning");
  return <>
    <ImageWarmupStatus />
    <section className="panel" aria-labelledby="data-heading">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="data-heading" className="m-0">Data</h2>
        {!active && !dataFailed && <BusyButton className="button-primary" busy={busy === "/runs"} busyLabel="Starting the Run…" disabled={busy !== null} onClick={() => void act("/runs", onStarted)}>Start now</BusyButton>}
        {dataWaiting && <BusyButton className="button-primary" busy={busy === `/runs/${run.run_id}/continue`} busyLabel="Checking FPL…" disabled={busy !== null} onClick={() => void act(`/runs/${run.run_id}/continue`, onChanged)}>Continue</BusyButton>}
      </div>
      <p className="muted">A Run starts here, whether you start it now or the schedule does. It fetches current FPL data and your squad, then waits for your Strategy.</p>
      {error && <p role="alert" className="error">{error}</p>}
      {missedSchedule && <p role="status">The scheduled Run for Gameweek {gameweek} was missed while the app was stopped.</p>}
      {!run && !missedSchedule && <p className="hint">No Run for this Gameweek yet.</p>}
      {run?.status === "running" && run.progress && run.stages?.data !== "done" && <ProgressIndicator progress={run.progress} />}
      {run?.status === "failed" && run.failure && <div role="alert" className="failure">
        <strong>{dataFailed ? "Required data is unavailable, so the Plan cannot be prepared." : `The Run failed at the ${run.failure.stage} step.`}</strong>
        <p>{run.failure.message}</p>
        <p>{run.failure.manual_fallback.text} <a href={run.failure.manual_fallback.url} target="_blank" rel="noreferrer">Open FPL transfers</a></p>
        <BusyButton className="button-primary" busy={busy === `/runs/${run.run_id}/retry`} busyLabel="Starting the retry…" disabled={busy !== null} onClick={() => void act(`/runs/${run.run_id}/retry`, onChanged)}>{dataFailed ? "Retry data" : "Retry run"}</BusyButton>
      </div>}
      {sources.length > 0 && <div className="overflow-x-auto">
        <table aria-label="Data sources" className="w-full text-left text-sm">
          <thead><tr><th scope="col">Source</th><th scope="col">Need</th><th scope="col">Status</th><th scope="col">As of</th></tr></thead>
          <tbody>{sources.map((source) => <tr key={source.id}>
            <th scope="row" className="font-semibold">{source.label}<span className="block font-normal text-[color:var(--muted)]">{source.detail}</span></th>
            <td>{source.required ? "Required" : "Optional"}</td>
            <td><span className={`source-status source-${source.status}`}>{STATUS[source.status]}</span></td>
            <td>{source.fetched_at ? <time dateTime={source.fetched_at}>{formatTime(source.fetched_at)}</time> : "—"}</td>
          </tr>)}</tbody>
        </table>
      </div>}
      {warnings.length > 0 && <div role="status" aria-label="Data warnings" className="warnings">
        <p className="m-0 font-semibold">Planning continues without these optional sources:</p>
        <ul>{warnings.map((source) => <li key={source.id}>{source.detail}</li>)}</ul>
      </div>}
      {run?.status === "done" ? <Link className="button-secondary mt-3" to="/?stage=plan">Open the proposed Plan</Link>
        : run?.stages?.prior_retrospective === "waiting" ? <Link className="button-secondary mt-3" to="/?stage=prior_retrospective">Review Gameweek {run.prior_retrospective_gameweek} Retrospective</Link>
        : run?.stages?.data === "done" && <Link className="button-secondary mt-3" to="/?stage=strategy">Continue to Strategy</Link>}
    </section>
    {run && <CollapsibleSection id="run-panel-details" title="Run details" defaultOpen={false}>
      <RunDetails run={run} playerLabel={label} positions={positions} showExplanation />
    </CollapsibleSection>}
    {gameweek !== null && <CollapsibleSection id="gameweek-runs" title="Saved Runs" defaultOpen={false}><RunHistory gameweek={gameweek} /></CollapsibleSection>}
  </>;
}

function formatTime(value: string): string {
  return new Date(value).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}
