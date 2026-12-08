import { Link } from "react-router-dom";
import { StageIcon } from "./StageIcon";
import type { Stage, StageId } from "./stages";

const SURFACES: Record<Stage["state"], string> = {
  Current: "border-primary bg-primary text-[color:var(--primary-foreground)]",
  Done: "border-[color:var(--stage-done-bg)] bg-[var(--stage-done-bg)] text-[color:var(--stage-done-fg)]",
  Saved: "border-[color:var(--stage-done-bg)] bg-[var(--stage-done-bg)] text-[color:var(--stage-done-fg)]",
  Upcoming: "border-border bg-surface text-foreground",
  Pending: "border-border bg-surface text-foreground",
  Empty: "border-border bg-surface text-foreground",
  Bypassed: "border-[color:var(--stage-done-bg)] bg-[var(--stage-done-bg)] text-[color:var(--stage-done-fg)]",
  Stale: "border-dashed border-border bg-surface text-foreground",
  Failed: "border-[color:var(--danger)] bg-surface text-foreground",
  "To review": "border-2 border-primary bg-surface text-foreground",
};
const CURRENT = SURFACES.Current;

// The persistent linear map. Every stage is a link; its state is written out, not only coloured.
// Tiles are never narrower than their name and wrap onto a second row on small screens.
export function StageMap({ stages, selected, href }: { stages: Stage[]; selected: StageId; href: (stage: StageId) => string }) {
  const currentIndex = stages.findIndex((stage) => stage.current);
  return <nav aria-label="Gameweek stages" className="my-4">
    <ol className="m-0 flex list-none flex-wrap gap-1.5 p-0">
      {stages.map((stage, index) => <li key={stage.id} className={`flex-[1_0_5.25rem] border-b-[3px] pb-1 ${stage.id === selected ? "border-primary" : "border-transparent"}`}>
        <Link to={href(stage.id)} aria-current={stage.current || stage.state === "Current" ? "step" : stage.id === selected ? "page" : undefined} data-selected={stage.id === selected || undefined}
          state={index < currentIndex && (stage.state === "Done" || stage.state === "Bypassed") ? { viewedFrom: stages[currentIndex].id } : undefined}
          className={`flex h-full min-h-[4.5rem] flex-col items-center justify-center gap-0.5 rounded-lg border px-0.5 py-1.5 text-center no-underline ${stage.current && stage.state !== "Failed" ? CURRENT : SURFACES[stage.state]}`}>
          <StageIcon stage={stage.id} />
          <span className="text-xs font-semibold leading-tight sm:text-sm">{stage.label}</span>
          <span className="text-[0.7rem] leading-tight">{stage.state}</span>
        </Link>
      </li>)}
    </ol>
  </nav>;
}
