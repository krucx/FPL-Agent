import { Link } from "react-router-dom";

// Why a Run is paused (backend: fpl_agent.workflow.pause). Commands arrive in backticks.
export interface Pause {
  reason: string;
  steps: string[];
  action: { label: string; stage: string };
}

// The steps that unblock a paused Run, then the way to the button that does it.
export function PauseSteps({ pause, onFollow }: { pause: Pause; onFollow?: () => void }) {
  return <div className="pause-steps">
    <ol className="m-0 grid list-decimal gap-1 pl-5">
      {pause.steps.map((step) => <li key={step}>{step.split("`").map((part, index) => index % 2 ? <code key={index}>{part}</code> : part)}</li>)}
    </ol>
    <Link className="button-primary inline-flex min-h-11 items-center justify-self-start" to={`/?stage=${pause.action.stage}`} onClick={onFollow}>{pause.action.label}</Link>
  </div>;
}
