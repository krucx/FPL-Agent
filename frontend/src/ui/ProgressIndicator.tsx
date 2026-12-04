import "./progress.css";

export interface ProgressInfo {
  stage: string;
  context: string;
  percent: number;
  state?: "idle" | "running" | "complete" | "failed";
}

export function ProgressIndicator({ progress }: { progress: ProgressInfo }) {
  const percent = Math.max(0, Math.min(100, progress.percent));
  return <section className={`job-progress${progress.state === "failed" ? " is-failed" : ""}`} aria-label="Work progress">
    <div className="job-progress-heading"><strong>{progress.stage}</strong><span>{percent}%</span></div>
    <div className="job-progress-bar" role="progressbar" aria-label="Progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}>
      <span style={{ width: `${percent}%` }} />
    </div>
    <p aria-live="polite" aria-atomic="true"><span className="sr-only">{progress.stage}. </span>{progress.context}</p>
  </section>;
}
