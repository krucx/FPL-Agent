import { Link } from "react-router-dom";
import { StageIcon } from "./StageIcon";
import type { Stage, StageId, StageState } from "./stages";
import "./stage-flow.css";

// How a node looks. The state is also written out under it, never shown by colour alone.
const LOOK: Record<StageState, string> = {
  Done: "done", Saved: "done", Bypassed: "done",
  "In progress": "running", "Waiting for you": "waiting", "Waiting for results": "waiting", "To review": "review",
  Upcoming: "upcoming", Pending: "upcoming", Empty: "upcoming",
  Stale: "stale", Failed: "failed",
};

const CHECK = "M5 12.5 10 17 19 7";
const ALERT = "M12 7v6m0 4h.01";

function Node({ stage }: { stage: Stage }) {
  const look = LOOK[stage.state];
  const glyph = look === "done" ? CHECK : look === "failed" ? ALERT : null;
  return <i aria-hidden="true">
    {glyph
      ? <svg focusable="false" viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round"><path d={glyph} /></svg>
      : <StageIcon stage={stage.id} />}
  </i>;
}

// The persistent Gameweek flow: stages as connected nodes in order, with the connectors filled
// up to the current stage. Every node is a link. It runs across on wide screens and down on phones.
export function StageMap({ stages, selected, href }: { stages: Stage[]; selected: StageId; href: (stage: StageId) => string }) {
  const currentIndex = stages.findIndex((stage) => stage.current);
  return <nav aria-label="Gameweek stages" className="stage-flow">
    <ol>
      {stages.map((stage, index) => <li key={stage.id} data-look={LOOK[stage.state]} data-current={stage.current || undefined} data-reached={stage.reached || undefined}>
        <Link to={href(stage.id)} aria-current={stage.current ? "step" : stage.id === selected ? "page" : undefined} data-selected={stage.id === selected || undefined}
          state={index < currentIndex && (stage.state === "Done" || stage.state === "Bypassed") ? { viewedFrom: stages[currentIndex].id } : undefined}>
          <Node stage={stage} />
          <span><b>{stage.label}</b> <span>{stage.state}</span></span>
        </Link>
      </li>)}
    </ol>
  </nav>;
}
