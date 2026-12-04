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
  outcome?: { actual_points?: number } | null;
  trace_url: string | null;
};

function readableStatus(status: string) {
  return status.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export function RunHistory() {
  const [runs, setRuns] = useState<RunRecord[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = () => { setError(null); setRuns(null); void api<RunRecord[]>("/runs").then((value) => { setRuns(value); setError(null); }).catch((reason: unknown) => setError(reason instanceof Error ? reason.message : "Could not load run history")); };
  useEffect(() => { load(); }, []);

  return (
    <section className="history-page" aria-labelledby="run-history-title">
      <header className="history-heading">
        <div><p className="eyebrow">PAST RECOMMENDATIONS</p><h1 id="run-history-title">Run history</h1></div>
        <p>Review each run, its Gameweek, result and trace.</p>
      </header>
      {error ? <LoadError label="Run history is unavailable" message={error} onRetry={load} /> : null}
      {runs === null && !error ? <p className="history-state" role="status">Loading run history…</p> : null}
      {runs?.length === 0 ? <div className="history-state"><strong>No runs yet</strong><span>Completed runs will appear here with their outcomes and traces.</span></div> : null}
      {runs && runs.length > 0 ? <div className="history-table-wrap" role="region" aria-label="Past agent runs table" tabIndex={0}>
        <table className="history-table">
          <caption className="sr-only">Past agent runs</caption>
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
