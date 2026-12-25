import { Avatar } from "../players/PlayerSearch";
import type { Player as SearchPlayer } from "../players/search";
import { money, pts, signed } from "./format";
import type { Plan, Player } from "./types";
import type { ChipReport } from "../chips/types";
import type { EditBody } from "./PlanEditActions";

function profile(player: Player, players: SearchPlayer[]): SearchPlayer {
  return players.find((candidate) => candidate.id === player.id) ?? {
    id: player.id,
    web_name: player.name,
    full_name: player.name,
    club_name: player.club,
    club_code: player.club,
    position: player.position === "GK" ? "Goalkeeper" : player.position === "DEF" ? "Defender" : player.position === "MID" ? "Midfielder" : "Forward",
    price: player.price / 10,
    availability: player.status === "a" ? "Available" : player.news || "Unavailable",
    photo_url: null,
    badge_url: null,
    projected_points: player.projected_points,
  };
}

function PlayerCard({ player, players, label }: { player: Player; players: SearchPlayer[]; label?: string }) {
  const person = profile(player, players);
  const name = `${person.web_name}, ${person.club_name}, ${person.position}, ${money(player.price)}`;
  return <div className="plan-player" role="group" aria-label={label ? `${label}: ${name}` : name}>
    <Avatar player={person} />
    <span className="plan-player-copy"><strong>{person.web_name}</strong><span>{person.club_name} · {person.position}</span><b>{money(player.price)}</b></span>
  </div>;
}

export function PlanSummary({ plan, players, chips, busy = false, onEdit }: { plan: Plan; players: SearchPlayer[]; chips?: ChipReport; busy?: boolean; onEdit?: (body: EditBody) => void }) {
  const gainText = (value: number) => value < 0 ? `${signed(value)} points, a loss` : `${signed(value)} points`;
  const advice = plan.chip ? chips?.advice.find((item) => item.name === plan.chip) : null;
  const verdict = chips?.verdict;
  const agentSelectedChip = plan.chip !== null && plan.chip === chips?.recommended?.name;
  const ownerSelectedChip = plan.chip !== null && !agentSelectedChip;
  const replacesSquad = plan.chip === "wildcard" || plan.chip === "freehit";
  const available = [...new Map((chips?.slots ?? []).filter((slot) => slot.status === "available" && slot.supported).map((slot) => [slot.name, slot])).values()];
  function choose(value: string) {
    if (!onEdit) return;
    const chip = value || null;
    const replacesSquad = chip === "wildcard" || chip === "freehit";
    const needsConfirmation = Boolean(plan.has_manual_edits && replacesSquad);
    const confirmDiscard = Boolean(needsConfirmation && window.confirm("Choosing this chip rebuilds the squad and discards your manual edits. Continue?"));
    if (needsConfirmation && !confirmDiscard) return;
    onEdit({ chip, ...(confirmDiscard ? { confirm_discard: true } : {}) });
  }
  return <div className="plan-summary-cards" role="group" aria-label="Plan summary">
    <section className="plan-chip-decision" aria-label="Chip decision">
      {onEdit && <label className="plan-chip-choice">Choose a chip to play
        <select aria-label="Choose a chip to play" value={plan.chip ?? ""} disabled={busy} onChange={(event) => choose(event.target.value)}>
          <option value="">No chip</option>
          {available.map((slot) => <option key={slot.name} value={slot.name}>{slot.label}</option>)}
        </select>
      </label>}
      {plan.chip ? <>
        <h3>Play {advice?.label ?? friendlyChipName(plan.chip)}</h3>
        <p>{ownerSelectedChip ? ownerChipChoiceText(plan.chip, advice, chips?.recommended ?? null) : advice ? `Agent advice — ${advice.action === "play" ? "Play now" : advice.action.replace(/^\w/, (letter) => letter.toUpperCase())}: ${advice.reason}` : "This team is built for the selected chip."}</p>
        {agentSelectedChip && <p className="muted">The agent&apos;s squad, lineup and captain were built for this chip.</p>}
        {replacesSquad && <p className="muted">{squadRebuildText(plan.chip, plan.transfers.length, plan.chip_comparison?.projected_difference)}</p>}
        {plan.edited_by_owner && <p role="status">Your edits may change the chip&apos;s value. Review the team before confirming.</p>}
        {verdict && verdict.reason !== advice?.reason && <p className="plan-chip-verdict">Agent advice — {verdict.action.replace(/^\w/, (letter) => letter.toUpperCase())}: {verdict.reason}</p>}
        {plan.chip_comparison && <p className="plan-chip-delta">{plan.chip_comparison.projected_difference >= 0 ? "+" : ""}{pts(plan.chip_comparison.projected_difference)} projected points vs no chip</p>}
      </> : <p>{verdict ? `Agent advice — ${verdict.action.replace(/^\w/, (letter) => letter.toUpperCase())}: ${verdict.reason}` : "No chip recommended this Gameweek."}</p>}
    </section>
    <section className="plan-transfers" aria-label="Transfers">
      <h3>Transfers</h3>
      {plan.transfers.length === 0 ? <p className="plan-empty">No transfers this Gameweek. Your free transfer is banked.</p> : <div className="plan-transfer-list">
        {plan.transfers.map((transfer) => <article className={`plan-transfer${transfer.points_diff < 0 ? " plan-transfer-negative" : ""}`} key={transfer.in.id} role="group" aria-label={`Transfer: out ${transfer.out.name}, in ${transfer.in.name}, gain ${gainText(transfer.points_diff)}`}>
          <PlayerCard player={transfer.out} players={players} label="Out" />
          <span className="plan-transfer-arrow" aria-hidden="true">→</span>
          <PlayerCard player={transfer.in} players={players} label="In" />
          <p className="plan-transfer-gain">{signed(transfer.points_diff)} points over {plan.horizon} Gameweeks{transfer.points_diff < 0 ? " (projected loss)" : ""}</p>
        </article>)}
      </div>}
    </section>
    <div className="plan-captains" aria-label="Captaincy">
      <section><h3>Captain</h3><PlayerCard player={plan.captain} players={players} label="Captain" /></section>
      <section><h3>Vice-captain</h3><PlayerCard player={plan.vice_captain} players={players} label="Vice-captain" /></section>
    </div>
    <dl className="plan-stats" aria-label="Plan statistics">
      <div className={`plan-stat${plan.bank_after < 0 ? " plan-stat-negative" : ""}`}><dt>Bank after</dt><dd className="plan-stat-value">{money(plan.bank_after)}</dd></div>
      <div className={`plan-stat${plan.hit_cost > 0 ? " plan-stat-hit" : ""}`}><dt>Hit cost</dt><dd className="plan-stat-value">{plan.hit_cost === 0 ? "No hit" : `${plan.hit_cost} point hit`}</dd></div>
      <div className={`plan-stat${plan.net_gain < 0 ? " plan-stat-negative" : ""}`}><dt>Projected points vs keeping the current team</dt><dd className="plan-stat-value">{pts(plan.projected_points)} vs {pts(plan.keep_points)} · {plan.net_gain < 0 ? `${signed(plan.net_gain)} net loss` : `${signed(plan.net_gain)} net`}{plan.hit_cost > 0 ? " after the hit" : ""}</dd></div>
    </dl>
  </div>;
}

function ownerChipChoiceText(
  chip: string,
  advice: ChipReport["advice"][number] | null | undefined,
  recommended: ChipReport["recommended"],
): string {
  const name = friendlyChipName(chip);
  if (advice?.action === "hold") return `You chose ${name}; the agent advises holding it.`;
  if (advice?.action === "play") return `You chose ${name}; the agent advises playing it now.`;
  if (advice?.action === "unsupported") return `You chose ${name}; the agent does not support it.`;
  if (recommended) return `You chose ${name}; the agent recommends ${recommended.label}.`;
  return `You chose ${name}; the agent did not recommend a chip.`;
}

function squadRebuildText(chip: string, transferCount: number, difference?: number): string {
  const name = friendlyChipName(chip);
  if (transferCount > 0) {
    return `${name} rebuilt the squad with ${transferCount} ${transferCount === 1 ? "transfer" : "transfers"}.`;
  }
  return `${name} made no squad changes${difference === undefined ? "." : `: ${signed(difference)} projected points.`}`;
}

export function friendlyChipName(name: string): string {
  const labels: Record<string, string> = { wildcard: "Wildcard", freehit: "Free Hit", bboost: "Bench Boost", "3xc": "Triple Captain" };
  return labels[name] ?? name.replace(/[_-]/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}
