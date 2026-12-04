import type { Player as SearchPlayer } from "../players/search";
import { CollapsibleSection } from "../ui/CollapsibleSection";
import { Avatar } from "../players/PlayerSearch";
import { money, availability } from "./format";
import { Pitch } from "./Pitch";
import type { CurrentTeam, Plan, Player } from "./types";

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
  const roles = (team: { captain: number | null; vice_captain: number | null }) => new Map([[team.captain, "Captain"], [team.vice_captain, "Vice-captain"]]);
  const currentRoles = roles(current);
  const proposedRoles = roles({ captain: proposed.captain.id, vice_captain: proposed.vice_captain.id });
  for (const id of new Set([...currentRoles.keys(), ...proposedRoles.keys()])) {
    if (currentRoles.get(id) !== proposedRoles.get(id)) {
      const role = proposedRoles.get(id) ?? currentRoles.get(id);
      if (role) add(id as number, `${role} changed`);
    }
  }
  return changes;
}

function BenchRow({ label, bench, other, players, changes }: { label: string; bench: Player[]; other: Player[]; players: SearchPlayer[]; changes: Map<number, string[]> }) {
  return <div className="bench-row" aria-label={`${label} bench`}>
    <strong>{label}</strong>
    <ul>{bench.map((player, index) => {
      const changed = other[index]?.id !== player.id;
      const indexed = players.find((item) => item.id === player.id) ?? {
        id: player.id, web_name: player.name, full_name: player.name, club_name: player.club, club_code: player.club,
        position: player.position === "GK" ? "Goalkeeper" : player.position === "DEF" ? "Defender" : player.position === "MID" ? "Midfielder" : "Forward",
        price: player.price / 10, availability: player.status === "a" ? "Available" : player.news || "Unavailable", photo_url: null, badge_url: null,
        projected_points: player.projected_points,
      } as SearchPlayer;
      const flag = availability(player);
      return <li key={player.id} className={changed ? "bench-slot changed" : "bench-slot"}>
        <span className="bench-player"><Avatar player={indexed} size="small" /><span>{index + 1}. {player.name}</span></span><span>{player.club} · {money(player.price)} · {player.projected_points.toFixed(1)} pts</span>{flag && <span className="flag">{flag}</span>}{changes.get(player.id)?.filter((change) => change !== "From bench").map((change) => <span className="change-label" key={change}>{change}</span>)}{changed && <span className="change-label">Changed</span>}
      </li>;
    })}</ul>
  </div>;
}

export function TeamComparison({ current, proposed, players = [] }: { current: CurrentTeam; proposed: Plan; players?: SearchPlayer[] }) {
  const changes = getTeamChanges(current, proposed);
  const identical = proposed.transfers.length === 0 && current.xi.map((p) => p.id).join(",") === proposed.xi.map((p) => p.id).join(",") && current.bench.map((p) => p.id).join(",") === proposed.bench.map((p) => p.id).join(",") && current.captain === proposed.captain.id && current.vice_captain === proposed.vice_captain.id;
  return <CollapsibleSection id="team-comparison" title="Team comparison" defaultOpen>
    {identical && <p className="team-identical" role="status">No transfers proposed; the teams are identical.</p>}
    <ul className="change-legend" aria-label="Team change legend">
      <li><span className="change-label">Out</span> Leaving the squad</li>
      <li><span className="change-label">In</span> Joining the squad</li>
      <li><span className="change-label">From bench</span> Promoted to the XI</li>
      <li><span className="change-label">Captain / Vice</span> Role changed</li>
    </ul>
    <div className="team-pitches">
      <div className="comparison-side"><h3>Current</h3><Pitch label="Current team" xi={current.xi} bench={[]} captain={current.captain} vice={current.vice_captain} players={players} changes={changes} /></div>
      <div className="comparison-side"><h3>Proposed</h3><Pitch label="Proposed team" xi={proposed.xi} bench={[]} captain={proposed.captain.id} vice={proposed.vice_captain.id} players={players} changes={changes} /></div>
    </div>
    <div className="bench-comparison" role="group" aria-label="Bench comparison">
      <BenchRow label="Current" bench={current.bench} other={proposed.bench} players={players} changes={changes} />
      <BenchRow label="Proposed" bench={proposed.bench} other={current.bench} players={players} changes={changes} />
    </div>
  </CollapsibleSection>;
}
