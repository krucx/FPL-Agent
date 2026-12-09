import { CollapsibleSection } from "../ui/CollapsibleSection";
import type { CardsDoc } from "./CardsAndExperts";

// "Your team" and "Club and position trends" (spec T1), and the notes that cite rows of every part (T3).
type Alternative = { id: number; name: string; price: number; actual: number };
export type TeamPlayer = { id: number; cite: string; name: string; position: string; role: "starter" | "bench"; captain: boolean; vice_captain: boolean; projected: number | null; actual: number; minutes: number; alternative: Alternative | null };
type Side = { id: number; name: string; projected: number | null; actual: number };
export type TeamDoc = { players: TeamPlayer[]; transfers: { cite: string; in: Side; out: Side; difference: number }[]; alternatives_available: boolean };
export type TrendGroup = { cite: string; club: string; position: string; projected: number; actual: number; difference: number; below: number; above: number; goals: number; clean_sheets: number; xg: number; owned: boolean; flag: "cold_owned" | "hot_unowned" | null };
export type TrendsDoc = { gameweeks: number[]; groups: TrendGroup[] };
export type Note = { text: string; cite: string };
export type ReviewNotes = { source: string; went_well: Note[]; went_wrong: Note[]; improve: Note[] };

const signed = (n: number) => (n > 0 ? `+${n}` : n < 0 ? `−${-n}` : "0");
const points = (n: number | null) => (n === null ? "—" : String(n));
const role = (p: TeamPlayer) => [p.captain ? "Captain" : p.vice_captain ? "Vice-captain" : null, p.role === "bench" ? "Bench" : "Starting"].filter(Boolean).join(" · ");

export function YourTeam({ team }: { team: TeamDoc }) {
  const wasted = team.players.filter((p) => p.role === "bench").reduce((sum, p) => sum + p.actual, 0);
  return <CollapsibleSection id="retro-your-team" title="Your team" summary={`${team.players.length} players · ${wasted} bench points`}>
    <div className="retro-table-wrap" role="region" aria-label="Your team table" tabIndex={0}>
      <table className="retro-table">
        <thead><tr><th scope="col">Player</th><th scope="col">Role</th><th scope="col">Projected</th><th scope="col">Actual</th><th scope="col">Best affordable alternative</th></tr></thead>
        <tbody>{team.players.map((p) => <tr key={p.id}>
          <th scope="row">{p.name}<span className="metric-detail"> {p.position}</span></th>
          <td>{role(p)}</td><td>{points(p.projected)}</td><td>{p.actual}</td>
          <td>{p.alternative ? <>{p.alternative.name}<span className="metric-detail"> £{p.alternative.price}m · {p.alternative.actual} points</span></> : "—"}</td>
        </tr>)}</tbody>
      </table>
    </div>
    {!team.alternatives_available && <p className="metric-detail">The best affordable alternative needs the prices saved at the Deadline, which this Gameweek does not have.</p>}
    {team.transfers.length > 0 && <>
      <h3>Transfers in against out</h3>
      <ul className="retro-list">{team.transfers.map((t) => <li key={t.cite}>
        <span>{t.in.name} in</span> {t.in.actual} points, <span>{t.out.name} out</span> {t.out.actual} points
        <span className={t.difference >= 0 ? "delta-positive" : "retro-negative"}> {signed(t.difference)}</span>
      </li>)}</ul>
    </>}
  </CollapsibleSection>;
}

const FLAG = { cold_owned: "Cold, and you hold them", hot_unowned: "Hot, and you do not hold them" } as const;

export function Trends({ trends }: { trends: TrendsDoc }) {
  const flagged = trends.groups.filter((g) => g.flag);
  const span = trends.gameweeks.length ? `Gameweeks ${trends.gameweeks[0]} to ${trends.gameweeks[trends.gameweeks.length - 1]}` : "No finished Gameweeks";
  return <CollapsibleSection id="retro-trends" title="Club and position trends" summary={`${flagged.length} flagged`}>
    <p className="metric-detail">{span}: actual points against projection, for every player in the group.</p>
    {flagged.length === 0 ? <p className="retro-empty">No group the owner holds is cold and no group the owner lacks is hot.</p> : <ul className="retro-list trend-list">
      {flagged.map((g) => <li key={g.cite} className="trend-card">
        <strong>{g.club} {g.position}</strong>
        <span className={g.flag === "cold_owned" ? "retro-negative" : "delta-positive"}>{FLAG[g.flag!]}</span>
        <span className="metric-detail">{g.actual} actual against {g.projected} projected ({signed(g.difference)}) · {g.goals} goals · {g.clean_sheets} clean sheets · {g.xg} xG</span>
      </li>)}
    </ul>}
  </CollapsibleSection>;
}

const KINDS = [["went_well", "Went well"], ["went_wrong", "Went wrong"], ["improve", "To improve"]] as const;

function source(cite: string, team?: TeamDoc, trends?: TrendsDoc, cards?: CardsDoc): string {
  const [kind, id] = cite.split(":");
  if (kind === "headline") return "Headline";
  if (kind === "captain") return "Captain";
  if (kind === "player") return `Your team: ${team?.players.find((p) => String(p.id) === id)?.name ?? id}`;
  if (kind === "alternative") return `Your team: best alternative for ${team?.players.find((p) => String(p.id) === id)?.name ?? id}`;
  if (kind === "transfer") { const t = team?.transfers.find((x) => x.cite === cite); return t ? `Your team: ${t.in.name} in, ${t.out.name} out` : "Your team: transfers"; }
  if (kind === "trend") { const g = trends?.groups.find((x) => x.cite === cite); return `Trends: ${g ? `${g.club} ${g.position}` : id}`; }
  if (kind === "cards") return `Cards: ${cards?.groups.find((g) => g.cite === cite)?.label ?? id}`;
  if (kind === "curation") return "Cards: curated against code's top 8";
  if (kind === "experts") return "Experts: kept against dropped picks";
  return cite;
}

// Notes written before citations were strings; they have nothing to cite.
const asNote = (note: Note | string): Note => (typeof note === "string" ? { text: note, cite: "" } : note);

export function Notes({ notes, team, trends, cards }: { notes: ReviewNotes; team?: TeamDoc; trends?: TrendsDoc; cards?: CardsDoc }) {
  return <section className="retro-narrative"><h3>Review notes</h3>
    <p className="narrative-source">Written by {notes.source === "llm" ? "the model" : "code"} from the rows above.</p>
    {KINDS.flatMap(([kind, label]) => notes[kind].map(asNote).map((note, i) => <p key={`${kind}-${i}`}>
      <strong>{label}</strong> {note.text}{note.cite && <span className="metric-detail"> · {source(note.cite, team, trends, cards)}</span>}
    </p>))}
  </section>;
}
