import type { CurrentTeam, Player } from "./types";
import { availability, money, pts } from "./format";

function Card({ p, captain, vice }: { p: Player; captain: boolean; vice: boolean }) {
  const flag = availability(p);
  return (
    <li className={`card${flag ? " flagged" : ""}`} data-testid={`player-${p.id}`}>
      <strong>{p.name}</strong>
      {captain && <abbr title="Captain">C</abbr>}
      {vice && <abbr title="Vice-captain">V</abbr>}
      <span className="muted">
        {p.club} · {money(p.price)}
      </span>
      <span>{pts(p.projected_points)} pts</span>
      {flag && (
        <span className="flag" title={p.news}>
          {flag}
        </span>
      )}
    </li>
  );
}

export function Pitch({
  xi,
  bench,
  captain,
  vice,
  label,
}: {
  xi: Player[];
  bench: Player[];
  captain: number | null;
  vice: number | null;
  label: string;
}) {
  const rows = (["GK", "DEF", "MID", "FWD"] as const).map((pos) => xi.filter((p) => p.position === pos));
  return (
    <section aria-label={label} className="pitch-wrap">
      <div className="pitch">
        {rows.map((row, i) => (
          <ul key={i} className="line">
            {row.map((p) => (
              <Card key={p.id} p={p} captain={p.id === captain} vice={p.id === vice} />
            ))}
          </ul>
        ))}
      </div>
      <ul className="bench" aria-label="Bench">
        {bench.map((p) => (
          <Card key={p.id} p={p} captain={p.id === captain} vice={p.id === vice} />
        ))}
      </ul>
    </section>
  );
}

export function CurrentTeamView({ team }: { team: CurrentTeam }) {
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
      />
    </>
  );
}
