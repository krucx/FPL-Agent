import { useId, useState } from "react";
import type { Player as SearchPlayer } from "../players/search";
import { CollapsibleSection } from "../ui/CollapsibleSection";
import { Pitch } from "./Pitch";
import { BankLine } from "./PlanBudget";
import type { CurrentTeam, Plan } from "./types";
import type { EditBody } from "./PlanEditActions";
import type { Insight } from "./ReplaceModal";

export function getTeamChanges(current: CurrentTeam, proposed: Plan) {
  const changes = new Map<number, string[]>();
  const add = (id: number, label: string) => {
    const labels = changes.get(id) ?? [];
    if (!labels.includes(label)) changes.set(id, [...labels, label]);
  };
  proposed.transfers.forEach(({ out, in: incoming }) => { add(out.id, "Out"); add(incoming.id, "In"); });
  const currentXi = new Set(current.xi.map((player) => player.id));
  const currentBench = new Set(current.bench.map((player) => player.id));
  proposed.xi.forEach((player) => {
    if (!currentXi.has(player.id)) add(player.id, currentBench.has(player.id) ? "From bench" : "In");
  });
  return changes;
}

export function TeamComparison({ current, proposed, players = [], insights, onEdit, busy = false }: { current: CurrentTeam; proposed: Plan; players?: SearchPlayer[]; insights?: Record<string, Insight>; onEdit?: (body: EditBody) => void; busy?: boolean }) {
  const currentBankId = useId();
  const proposedBankId = useId();
  const [phoneView, setPhoneView] = useState<"current" | "proposed">(() => {
    try { return window.sessionStorage.getItem("fpl-team-view") === "current" ? "current" : "proposed"; }
    catch { return "proposed"; }
  });
  const selectPhoneView = (view: "current" | "proposed") => {
    setPhoneView(view);
    try { window.sessionStorage.setItem("fpl-team-view", view); } catch { /* The switch still works for this page view. */ }
  };
  const changes = getTeamChanges(current, proposed);
  const identical = proposed.transfers.length === 0 && current.xi.map((p) => p.id).join(",") === proposed.xi.map((p) => p.id).join(",") && current.bench.map((p) => p.id).join(",") === proposed.bench.map((p) => p.id).join(",") && current.captain === proposed.captain.id && current.vice_captain === proposed.vice_captain.id;
  const editHint = "Drag players to swap; drag C/V to change captain. Or tap, click, or use Space/Enter to pick up, then choose a target. Use the arrow keys or Tab to move between targets; Escape cancels.";
  return <CollapsibleSection id="team-comparison" title="Team comparison" defaultOpen>
    {identical && <p className="team-identical" role="status">No transfers proposed; the teams are identical.</p>}
    <ul className="change-legend" aria-label="Team change legend">
      <li><span className="change-label legend-change-icon label-out" title="Out" aria-label="Out" role="img">←</span> Leaving the squad</li>
      <li><span className="change-label legend-change-icon label-in" title="In" aria-label="In" role="img">→</span> Joining the squad</li>
      <li><span className="change-label legend-change-icon label-vice" title="From bench" aria-label="From bench" role="img">↑</span> Promoted to the XI</li>
      <li><abbr className="legend-role-label label-captain" title="Captain" aria-label="Captain" role="img">C</abbr> Captain</li>
      <li><abbr className="legend-role-label label-vice" title="Vice-captain" aria-label="Vice-captain" role="img">V</abbr> Vice-captain</li>
    </ul>
    <div className="team-view-switch" role="group" aria-label="Team view">
      <div>
        <button type="button" aria-describedby={proposedBankId} aria-pressed={phoneView === "proposed"} onClick={() => selectPhoneView("proposed")}>Proposed</button>
        <BankLine id={proposedBankId} label="Bank after" amount={proposed.bank_after} />
      </div>
      <div>
        <button type="button" aria-describedby={currentBankId} aria-pressed={phoneView === "current"} onClick={() => selectPhoneView("current")}>Current</button>
        <BankLine id={currentBankId} label="Bank" amount={current.bank} />
      </div>
    </div>
    <p id="pitch-edit-guidance" className="sr-only">{editHint}</p>
    <div className="team-pitches">
      <div className={`comparison-side current-side${phoneView === "current" ? " phone-active" : ""}`}><h3 title={editHint} aria-describedby="pitch-edit-guidance">Current</h3><Pitch label="Current team" bankLine={<BankLine label="Bank" amount={current.bank} />} xi={current.xi} bench={current.bench} captain={current.captain} vice={current.vice_captain} players={players} changes={changes} /></div>
      <div className={`comparison-side proposed-side${phoneView === "proposed" ? " phone-active" : ""}`}><h3 title={editHint} aria-describedby="pitch-edit-guidance">Proposed</h3><Pitch label="Proposed team" bankLine={<BankLine label="Bank after" amount={proposed.bank_after} />} xi={proposed.xi} bench={proposed.bench} captain={proposed.captain.id} vice={proposed.vice_captain.id} players={players} insights={insights} changes={changes} editable={!busy} plan={proposed} onEdit={onEdit} /></div>
    </div>
  </CollapsibleSection>;
}
