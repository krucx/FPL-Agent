import type { CurrentTeam, Player } from "./types";
import { availability, money, pts } from "./format";
import { Avatar } from "../players/PlayerSearch";
import type { Player as SearchPlayer } from "../players/search";
import { clubAccents } from "../ui/clubs";

function Card({ p, captain, vice, players, benchOrder, change }: { p: Player; captain: boolean; vice: boolean; players: SearchPlayer[]; benchOrder?: string; change?: string[] }) {
  const flag = availability(p);
  const indexed = players.find((player) => player.id === p.id);
  const visual: SearchPlayer = indexed ?? {
    id: p.id, web_name: p.name, full_name: p.name, club_name: p.club, club_code: p.club,
    position: p.position === "GK" ? "Goalkeeper" : p.position === "DEF" ? "Defender" : p.position === "MID" ? "Midfielder" : "Forward",
    price: p.price / 10, availability: p.status === "a" ? "Available" : p.news || "Unavailable", photo_url: null, badge_url: null,
    projected_points: p.projected_points,
  };
  const labelClass = (label: string) => label === "In" ? "label-in" : label === "Out" ? "label-out" : "";
  return (
    <li className={`card${flag ? " flagged" : ""}${change?.length ? " changed" : ""}`} data-testid={`player-${p.id}`} style={{ "--club-accent": (clubAccents as Record<string, string>)[p.club] ?? "var(--border)" } as React.CSSProperties}>
      {benchOrder && <span className="bench-order">{benchOrder}</span>}
      <details className="card-details">
        <summary className="player-title"><Avatar player={visual} size="small" initialsCount={1} /><strong>{visual.web_name}</strong></summary>
        <span className="card-extra">
          <span>{visual.full_name} · {p.club} · {money(p.price)}</span>
          {flag && <span className="flag" title={p.news}>{flag}{p.news ? ` · ${p.news}` : ""}</span>}
        </span>
      </details>
      <span className="card-key-info">{pts(p.projected_points)} pts</span>
      <span className="card-labels">
        {captain && <abbr className="role-label label-captain" title="Captain">C</abbr>}
        {vice && <abbr className="role-label label-vice" title="Vice-captain">V</abbr>}
        {change?.map((label) => <span className={`change-label ${labelClass(label)}`} key={label}>{label}</span>)}
      </span>
    </li>
  );
}

export function Pitch({
  xi,
  bench,
  captain,
  vice,
  label,
  players = [],
  changes,
}: {
  xi: Player[];
  bench: Player[];
  captain: number | null;
  vice: number | null;
  label: string;
  players?: SearchPlayer[];
  changes?: Map<number, string[]>;
}) {
  const rows = (["GK", "DEF", "MID", "FWD"] as const).map((pos) => xi.filter((p) => p.position === pos));
  return (
    <section aria-label={label} className="pitch-wrap">
      <div className="pitch">
        {rows.map((row, i) => <div className="pitch-row" key={i}>
          <span className="position-label">{(["GK", "DEF", "MID", "FWD"] as const)[i]}</span>
          <ul className="line" aria-label={({ GK: "Goalkeeper row", DEF: "Defender row", MID: "Midfielder row", FWD: "Forward row" } as const)[(["GK", "DEF", "MID", "FWD"] as const)[i]]}>
            {row.map((p) => <Card key={p.id} p={p} captain={p.id === captain} vice={p.id === vice} players={players} change={changes?.get(p.id)} />)}
          </ul>
        </div>)}
      </div>
      <ul className="bench" aria-label="Bench">
        {bench.map((p, i) => <Card key={p.id} p={p} captain={p.id === captain} vice={p.id === vice} players={players} benchOrder={i === 0 ? "Bench GK" : `Bench ${i}`} />)}
      </ul>
    </section>
  );
}

export function CurrentTeamView({ team, players = [] }: { team: CurrentTeam; players?: SearchPlayer[] }) {
  return (
    <>
      <p className="muted">
        Bank {money(team.bank)} · {team.free_transfers} free transfer
        {team.free_transfers === 1 ? "" : "s"}
      </p>
      <Pitch
        label="Current team"
        xi={team.xi}
        bench={team.bench}
        captain={team.captain}
        vice={team.vice_captain}
        players={players}
      />
    </>
  );
}
