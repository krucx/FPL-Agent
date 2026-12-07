import { useEffect, useState } from "react";
import { api } from "../api";
import { LoadError } from "../ui/LoadError";
import "./history.css";

type RunRecord = {
  run_id: string;
  status: string;
  gameweek: number | null;
  started_at: string;
  plan: { captain?: number; transfers?: { in_id?: number; out_id?: number }[] } | null;
  failure?: { message: string } | null;
  outcome?: { actual_points?: number } | null;
  trace_url: string | null;
};

function readableStatus(status: string) {
  return status.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export function RunHistory({ gameweek, runId }: { gameweek: number | null; runId?: string | null }) {
  const [runs, setRuns] = useState<RunRecord[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = () => {
    setRuns(null);
    const records = runId
      ? api<RunRecord>(`/runs/${encodeURIComponent(runId)}`).then((run) => [run])
      : api<RunRecord[]>("/runs?limit=500").then((value) => value.filter((run) => run.gameweek === gameweek));
    void records.then((value) => { setRuns(value); setError(null); })
      .catch((reason: unknown) => setError(reason instanceof Error ? reason.message : "Could not load run history"));
  };
  useEffect(() => { load(); }, [gameweek, runId]);

  return (
    <section className="history-page" aria-labelledby="run-history-title">
      <header className="history-heading">
        <div>{gameweek !== null && <p className="eyebrow">GAMEWEEK {gameweek}</p>}<h2 id="run-history-title">Runs</h2></div>
        <p>Review each run, its Gameweek, result and trace.</p>
      </header>
      {error ? <LoadError label="Run history is unavailable" message={error} onRetry={load} /> : null}
      {runs === null && !error ? <p className="history-state" role="status">Loading run history…</p> : null}
      {runs?.length === 0 ? <div className="history-state"><strong>No Runs saved</strong><span>Saved Runs appear here with their outcomes and traces.</span></div> : null}
      {runId && runs?.[0]?.failure && <p className="history-state">{runs[0].failure.message}</p>}
      {runs && runs.length > 0 ? <div className="history-table-wrap" role="region" aria-label="Saved Runs table" tabIndex={0}>
        <table className="history-table">
          <caption className="sr-only">Saved Runs</caption>
          <thead><tr><th scope="col">Gameweek</th><th scope="col">Started</th><th scope="col">Status</th><th scope="col">Outcome</th><th scope="col">Trace</th></tr></thead>
          <tbody>{runs.map((run) => <tr key={run.run_id}>
            <th scope="row">{run.gameweek ? `Gameweek ${run.gameweek}` : "Gameweek pending"}</th>
            <td data-label="Started"><time dateTime={run.started_at}>{new Date(run.started_at).toLocaleString()}</time></td>
            <td data-label="Status"><span className={`run-status run-status-${run.status}`}><span aria-hidden="true" className="status-dot" />{readableStatus(run.status)}</span></td>
            <td data-label="Outcome">{typeof run.outcome?.actual_points === "number" ? <strong>{run.outcome.actual_points} points</strong> : run.plan ? `${run.plan.transfers?.length ?? 0} proposed transfer${run.plan.transfers?.length === 1 ? "" : "s"}` : "Outcome pending"}</td>
            <td data-label="Trace">{run.trace_url ? <a className="trace-link" href={run.trace_url} target="_blank" rel="noreferrer">Open trace<span className="sr-only"> for {run.gameweek ? `Gameweek ${run.gameweek}` : run.run_id}</span><span aria-hidden="true"> ↗</span></a> : <span className="muted-value">—</span>}</td>
          </tr>)}</tbody>
        </table>
      </div> : null}
    </section>
  );
}
