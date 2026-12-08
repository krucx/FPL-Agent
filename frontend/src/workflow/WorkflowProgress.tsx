import { useEffect, useState } from "react";
import { api } from "../api";
import { ActionProgress } from "../ui/ActionProgress";
import { PauseSteps, type Pause } from "./PauseSteps";
import "./workflow-progress.css";

interface Progress {
  run_id: string;
  gameweek: number | null;
  stage: string;
  status: "running" | "waiting" | "failed" | "succeeded";
  detail: string;
  completed_tasks: string[];
  attempt: number;
  percent: number | null;
  estimate: { elapsed_s: number; duration_s: number; next_percent: number } | null;
  pause?: Pause | null;
  // What the backend prepared in the background for the next step (#181).
  ready_ahead?: string | null;
}

const STATUS = {
  running: "Running",
  waiting: "Paused",
  failed: "Failed",
  succeeded: "Succeeded",
};

const POLL_MS = 1000;

function statusLabel(progress: Progress) {
  if (progress.attempt === 1) return STATUS[progress.status];
  return `${progress.status === "running" ? "Retrying" : STATUS[progress.status]} (attempt ${progress.attempt})`;
}

// A paused Run is doing nothing, so it is named by where it stopped.
function heading(progress: Progress) {
  if (progress.status !== "waiting") return `${progress.stage} · ${statusLabel(progress)}`;
  return `Paused at ${progress.stage}${progress.attempt === 1 ? "" : ` (attempt ${progress.attempt})`}`;
}

function displayPercent(progress: Progress, sinceReading: number) {
  if (progress.status === "succeeded") return 100;
  if (progress.status !== "running" || progress.percent === null) return undefined;
  const { percent, estimate } = progress;
  if (!estimate) return Math.min(99, percent);
  const fraction = Math.min(1, (estimate.elapsed_s + sinceReading) / estimate.duration_s);
  return Math.min(99, estimate.next_percent - 1, Math.floor(percent + fraction * (estimate.next_percent - percent)));
}

export function WorkflowProgress({ gameweek, onRunChange }: { gameweek: number | null; onRunChange: () => void }) {
  const [reading, setReading] = useState<{ runs: Progress[]; at: number }>();
  const [disconnected, setDisconnected] = useState(false);
  const [now, setNow] = useState(0);

  useEffect(() => {
    let disposed = false;
    let timer: number;
    async function poll() {
      try {
        const runs = await api<Progress[]>("/workflow/progress");
        if (disposed) return;
        const at = performance.now();
        setReading({ runs, at });
        setNow(at);
        setDisconnected(false);
      } catch {
        if (!disposed) setDisconnected(true);
      } finally {
        if (!disposed) timer = window.setTimeout(poll, POLL_MS);
      }
    }
    void poll();
    return () => { disposed = true; window.clearTimeout(timer); };
  }, []);

  const interpolating = reading?.runs.some((run) => run.status === "running" && run.estimate);
  useEffect(() => {
    if (disconnected || !interpolating) return;
    const timer = window.setInterval(() => setNow(performance.now()), 200);
    return () => window.clearInterval(timer);
  }, [disconnected, interpolating]);

  const recommendation = reading?.runs.find((run) => run.stage !== "Retrospective");
  const runUpdate = recommendation && `${recommendation.run_id}/${recommendation.stage}/${recommendation.status}/${recommendation.attempt}`;
  useEffect(() => {
    if (runUpdate) onRunChange();
  }, [onRunChange, runUpdate]);

  const latestRetrospective = reading?.runs.find((run) => run.stage === "Retrospective");
  const visible = reading?.runs.filter((run) => run === recommendation || run === latestRetrospective || run.status === "running" || run.gameweek === gameweek) ?? [];
  const announcement = visible.map((run) => {
    const count = run.completed_tasks.length;
    const week = run.gameweek === null ? "" : `Gameweek ${run.gameweek}. `;
    const steps = run.pause ? ` ${run.pause.steps.join(" ").replaceAll("`", "")}` : "";
    return `${week}${run.stage}. ${statusLabel(run)}. ${run.detail}${steps} ${count} completed ${count === 1 ? "task" : "tasks"}.`;
  }).join(" ");

  return <>
    <div role="status" className="sr-only">{announcement}{disconnected && announcement && " Reconnecting to progress."}</div>
    {visible.length > 0 && <section aria-label="Workflow progress" className="workflow-progress">
      {disconnected && <p>Reconnecting to progress…</p>}
      {visible.map((run) => <ActionProgress
        key={run.run_id}
        className="workflow-progress-run"
        title={heading(run)}
        headingLevel={2}
        barLabel={`${run.stage} progress`}
        meta={run.gameweek !== null && <span>GW {run.gameweek}</span>}
        status={run.status}
        detail={run.detail}
        percent={displayPercent(run, Math.max(0, (now - (reading?.at ?? now)) / 1000))}
        completed={run.completed_tasks}
        // The status line above announces this work.
        live={false}
      >
        {run.pause && <PauseSteps pause={run.pause} />}
        {run.ready_ahead && <p>{run.ready_ahead}</p>}
      </ActionProgress>)}
    </section>}
  </>;
}
