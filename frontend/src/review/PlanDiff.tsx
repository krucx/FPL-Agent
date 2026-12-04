import { useState } from "react";
import type { Player, Plan } from "./types";
import { signed } from "./format";
import { Pitch } from "./Pitch";
import { PlayerSearch } from "../players/PlayerSearch";
import type { Player as SearchPlayer } from "../players/search";
import { CollapsibleSection } from "../ui/CollapsibleSection";
import { PlanSummary } from "./PlanSummary";

export interface EditBody {
  swap?: { out: number; in: number };
  captain?: number;
  vice_captain?: number;
}

export function PlanDiff({
  plan,
  players,
  busy,
  onEdit,
}: {
  plan: Plan;
  players: SearchPlayer[];
  busy: boolean;
  onEdit: (body: EditBody) => void;
}) {
  const squad = [...plan.xi, ...plan.bench, ...plan.transfers.map((transfer) => transfer.out)];
  const inSquad = new Set(squad.map((p) => p.id));
  const [out, setOut] = useState<number | null>(null);
  const [inn, setInn] = useState<number | null>(null);
  const toSearch = (p: Player): SearchPlayer => players.find((x) => x.id === p.id) ?? {
    id: p.id, web_name: p.name, full_name: p.name, club_name: p.club, club_code: p.club,
    position: p.position === "GK" ? "Goalkeeper" : p.position === "DEF" ? "Defender" : p.position === "MID" ? "Midfielder" : "Forward",
    price: p.price / 10, availability: p.status === "a" ? "Available" : p.news || "Unavailable", photo_url: null, badge_url: null, projected_points: p.projected_points,
  };
  const outSearch = squad.map(toSearch);
  const selectedOut = squad.find((p) => p.id === out);
  const outPos = selectedOut?.position;
  const swapPlayers = players.filter((p) => !inSquad.has(p.id) && outPos !== undefined && p.position === (outPos === "GK" ? "Goalkeeper" : outPos === "DEF" ? "Defender" : outPos === "MID" ? "Midfielder" : "Forward"));
  const spendable = (plan.bank_after + (selectedOut?.price ?? 0)) / 10;
  const unaffordable = (player: SearchPlayer) => player.price > spendable;
  const overBank = (player: SearchPlayer) => unaffordable(player) ? `£${(player.price - spendable).toFixed(1)}m over your bank` : undefined;
  const firstTransfer = plan.transfers[0];
  const transferSummary = firstTransfer
    ? `${firstTransfer.out.name} → ${firstTransfer.in.name}, ${plan.hit_cost === 0 ? "no hit" : `−${plan.hit_cost} point hit`}, ${signed(plan.net_gain)} pts`
    : `No transfers, ${plan.hit_cost === 0 ? "no hit" : `−${plan.hit_cost} point hit`}, ${signed(plan.net_gain)} pts`;
  return (
    <CollapsibleSection id="proposed-plan" title={`Proposed Plan for GW${plan.gameweek}`} regionLabel="Proposed Plan" summary={transferSummary}>
      <PlanSummary plan={plan} players={players} />
      <Pitch
        label="Proposed team"
        xi={plan.xi}
        bench={plan.bench}
        captain={plan.captain.id}
        vice={plan.vice_captain.id}
        players={players}
      />
      <CollapsibleSection id="edit-proposed-plan" title="Edit this Plan" defaultOpen={false}>
        <PlayerSearch label="Captain" players={plan.xi.map(toSearch)} selectedId={plan.captain.id} mineIds={plan.xi.map((p) => p.id)} allow={() => !busy} onSelect={(p) => onEdit({ captain: p.id })} />
        <PlayerSearch label="Vice-captain" players={plan.xi.map(toSearch)} selectedId={plan.vice_captain.id} mineIds={plan.xi.map((p) => p.id)} allow={() => !busy} onSelect={(p) => onEdit({ vice_captain: p.id })} />
        <fieldset>
          <legend>Swap a player</legend>
          <PlayerSearch label="Swap out" players={outSearch} selectedId={out} mineIds={outSearch.map((p) => p.id)} allow={() => !busy} onSelect={(p) => { setOut(p.id); setInn(null); }} />
          <PlayerSearch label="Swap in" players={swapPlayers} selectedId={inn} allow={() => !busy} disabled={unaffordable} reason={overBank} placeholder={outPos ? "Search eligible players" : "Choose a player to swap out first"} onSelect={(p) => setInn(p.id)} />
          <button
            type="button"
            disabled={busy || out === null || inn === null}
            onClick={() => out !== null && inn !== null && onEdit({ swap: { out, in: inn } })}
          >
            Re-optimise with this swap
          </button>
        </fieldset>
      </CollapsibleSection>
    </CollapsibleSection>
  );
}
