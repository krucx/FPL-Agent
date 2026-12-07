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
};

// The persistent linear map. Every stage is a link; its state is written out, not only coloured.
export function StageMap({ stages, selected, href }: { stages: Stage[]; selected: StageId; href: (stage: StageId) => string }) {
  return <nav aria-label="Gameweek stages" className="my-4">
    <ol className={`m-0 grid list-none gap-1.5 p-0 ${stages.length > 3 ? "grid-cols-4 md:grid-cols-7" : "grid-cols-3"}`}>
      {stages.map((stage) => <li key={stage.id} className={`min-w-0 border-b-[3px] pb-1 ${stage.id === selected ? "border-primary" : "border-transparent"}`}>
        <Link to={href(stage.id)} aria-current={stage.state === "Current" ? "step" : stage.id === selected ? "page" : undefined} data-selected={stage.id === selected || undefined}
          className={`flex h-full min-h-[4.5rem] flex-col items-center justify-center gap-0.5 rounded-lg border px-0.5 py-1.5 text-center no-underline ${SURFACES[stage.state]}`}>
          <StageIcon stage={stage.id} />
          <span className="max-w-full text-xs font-semibold leading-tight sm:text-sm">{stage.label}</span>
          <span className="text-[0.7rem] leading-tight">{stage.state}</span>
        </Link>
      </li>)}
    </ol>
  </nav>;
}
