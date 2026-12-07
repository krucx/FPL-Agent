import "./progress.css";

export interface ProgressInfo {
  stage: string;
  context: string;
  percent: number;
  state?: "idle" | "running" | "complete" | "failed";
}

const STAGE_LABELS: Record<string, string> = {
  "fetch data": "Fetching data",
  project: "Projecting points",
  optimise: "Optimising",
  chips: "Checking chips",
  explain: "Explaining",
  "grounding check": "Checking grounding",
  "fetch results": "Fetching results",
  compare: "Comparing results",
  "save lessons": "Saving lessons",
  "image warm-up": "Preparing player images",
};

function stageLabel(stage: string): string {
  return STAGE_LABELS[stage] ?? stage.replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export function ProgressIndicator({ progress }: { progress: ProgressInfo }) {
  const percent = Math.max(0, Math.min(100, progress.percent));
  const label = stageLabel(progress.stage);
  return <section className={`job-progress${progress.state === "failed" ? " is-failed" : ""}`} data-work-stage={progress.stage} aria-label="Work progress">
    <div className="job-progress-heading"><strong>{label}</strong><span>{percent}%</span></div>
    <div className="job-progress-bar" role="progressbar" aria-label="Progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}>
      <span style={{ width: `${percent}%` }} />
    </div>
    <p aria-live="polite" aria-atomic="true"><span className="sr-only">{label}. </span>{progress.context}</p>
  </section>;
}
