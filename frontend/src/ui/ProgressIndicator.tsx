import { ActionProgress, type ActionStatus } from "./ActionProgress";

// Progress of a background job (a Run stage, a Retrospective, image warm-up) in its weighted
// stage terms, shown with the shared progress component.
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

const STATUS: Record<NonNullable<ProgressInfo["state"]>, ActionStatus> = {
  idle: "waiting",
  running: "running",
  complete: "succeeded",
  failed: "failed",
};

function stageLabel(stage: string): string {
  return STAGE_LABELS[stage] ?? stage.replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export function ProgressIndicator({ progress }: { progress: ProgressInfo }) {
  return <ActionProgress
    title={stageLabel(progress.stage)}
    label="Work progress"
    status={STATUS[progress.state ?? "running"]}
    detail={progress.context}
    percent={progress.percent}
    showBar
    className="job-progress"
    stage={progress.stage}
  />;
}
