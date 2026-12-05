import type { Plan } from "./types";
import type { Player as SearchPlayer } from "../players/search";
import { CollapsibleSection } from "../ui/CollapsibleSection";
import { PlanSummary } from "./PlanSummary";
import type { ChipReport } from "../chips/types";
import type { EditBody } from "./PlanEditActions";

export type { EditBody } from "./PlanEditActions";

export function PlanDiff({ plan, players, busy, chips, onEdit }: { plan: Plan; players: SearchPlayer[]; busy: boolean; chips: ChipReport; onEdit: (body: EditBody) => void }) {
  const firstTransfer = plan.transfers[0];
  const transferSummary = firstTransfer ? `${firstTransfer.out.name} → ${firstTransfer.in.name}, ${plan.hit_cost === 0 ? "no hit" : `−${plan.hit_cost} point hit`}, ${plan.net_gain >= 0 ? "+" : ""}${plan.net_gain} pts` : `No transfers, ${plan.hit_cost === 0 ? "no hit" : `−${plan.hit_cost} point hit`}, ${plan.net_gain >= 0 ? "+" : ""}${plan.net_gain} pts`;
  return <CollapsibleSection id="proposed-plan" title={`Proposed Plan for GW${plan.gameweek}`} regionLabel="Proposed Plan" summary={transferSummary}>
    {plan.edited_by_owner && <p className="edited-plan" role="status">Edited by you. The explanation describes the agent's Plan.</p>}
    {plan.warnings.filter((warning) => warning.startsWith("This edit overrides")).map((warning) => <p className="warnings" role="alert" key={warning}>{warning}</p>)}
    <PlanSummary plan={plan} players={players} chips={chips} busy={busy} onEdit={onEdit} />
    <button type="button" className="button-secondary" disabled={busy || !plan.edited_by_owner} onClick={() => onEdit({ reset: true })}>Reset to the agent's Plan</button>
  </CollapsibleSection>;
}
