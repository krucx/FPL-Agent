import { useEffect, useState } from "react";
import { api } from "../api";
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

export function RunHistory() {
  const [runs, setRuns] = useState<RunRecord[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<RunRecord[]>("/runs")
      .then(setRuns)
      .catch((reason: unknown) => setError(reason instanceof Error ? reason.message : "Could not load run history"));
  }, []);

  return (
    <section className="run-history">
      <h1>Run history</h1>
      {error ? <p role="alert">{error}</p> : null}
      {runs === null && !error ? <p role="status">Loading run history…</p> : null}
      {runs?.length === 0 ? <p>No past Runs yet.</p> : null}
      {runs?.map((run) => (
        <article className="run-history-card" key={run.run_id}>
          <div>
            <h2>{run.gameweek ? `Gameweek ${run.gameweek}` : "Gameweek pending"}</h2>
            <p>{new Date(run.started_at).toLocaleString()} · {run.status}</p>
            {run.plan ? (
              <p>
                {run.plan.transfers?.length
                  ? `${run.plan.transfers.length} proposed transfer${run.plan.transfers.length === 1 ? "" : "s"}`
                  : "No transfers proposed"}
                {run.plan.captain ? ` · captain ID ${run.plan.captain}` : ""}
              </p>
            ) : null}
            {typeof run.outcome?.actual_points === "number" ? (
              <p>{run.outcome.actual_points} actual points</p>
            ) : null}
          </div>
          {run.trace_url ? (
            <a href={run.trace_url} target="_blank" rel="noreferrer">Open trace</a>
          ) : null}
        </article>
      ))}
    </section>
  );
}
