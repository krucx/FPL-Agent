import { Avatar } from "../players/PlayerSearch";
import type { Player as SearchPlayer } from "../players/search";
import { money, pts, signed } from "./format";
import type { Plan, Player } from "./types";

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

export function PlanSummary({ plan, players }: { plan: Plan; players: SearchPlayer[] }) {
  const gainText = (value: number) => value < 0 ? `${signed(value)} points, a loss` : `${signed(value)} points`;
  return <div className="plan-summary-cards" role="group" aria-label="Plan summary">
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
      <div className="plan-stat"><dt>Bank after</dt><dd className="plan-stat-value">{money(plan.bank_after)}</dd></div>
      <div className={`plan-stat${plan.hit_cost > 0 ? " plan-stat-hit" : ""}`}><dt>Hit cost</dt><dd className="plan-stat-value">{plan.hit_cost === 0 ? "No hit" : `${plan.hit_cost} point hit`}</dd></div>
      <div className={`plan-stat${plan.net_gain < 0 ? " plan-stat-negative" : ""}`}><dt>Projected points vs keeping the current team</dt><dd className="plan-stat-value">{pts(plan.projected_points)} vs {pts(plan.keep_points)} · {plan.net_gain < 0 ? `${signed(plan.net_gain)} net loss` : `${signed(plan.net_gain)} net`}{plan.hit_cost > 0 ? " after the hit" : ""}</dd></div>
    </dl>
  </div>;
}
