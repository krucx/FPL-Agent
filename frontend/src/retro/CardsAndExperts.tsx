import { CollapsibleSection } from "../ui/CollapsibleSection";
import "./CardsAndExperts.css";

// "Cards and experts" (spec T1, T4): how the Shortlist cards scored by Swipe, curation against
// code's top 8, and how expert picks did, dropped ones included. Records are shown only.
type CardOutcome = { id: number; name: string; team: string; position: number; category: string; projected: number | null; actual: number };
export type CardGroup = { cite: string; decision: string; label: string; cards: CardOutcome[]; actual: number; projected: number | null; average: number };
type Ranked = { id: number; name: string; rank: number; actual: number };
type Side = { players: Ranked[]; actual: number; average: number | null };
export type Comparison =
  | { cite: string; available: true; curated: Side; code: Side; code_targets: number; both: number }
  | { cite: string; available: false; reason: string };
export type CardsDoc = { groups: CardGroup[]; comparison: Comparison };
export type ExpertPick = { gameweek: number; expert: string; publisher: string | null; link: string | null; player_id: number | null; name: string; kept: boolean; why: string | null; actual: number | null };
type Tally = { picks: number; actual: number; average: number | null; unscored: number };
export type ExpertRecord = { expert: string; publisher: string | null; gameweeks: number[]; kept: Tally; dropped: Tally };
export type ExpertsDoc = { notice: string | null; picks: ExpertPick[]; records: ExpertRecord[] };

const count = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
const tally = (t: Tally) => (t.picks === 0 ? "—" : `${count(t.picks, "pick")}${t.average === null ? "" : ` · ${t.average} a pick`}${t.unscored ? ` · ${t.unscored} unscored` : ""}`);

function Side({ title, side }: { title: string; side: Side }) {
  return <div>
    <dt>{title}</dt>
    <dd>{side.average === null ? "—" : `${side.average} points a card`}<span className="metric-detail"> {count(side.players.length, "card")} · {side.players.map((p) => `${p.name} ${p.actual}`).join(", ") || "none"}</span></dd>
  </div>;
}

export default function CardsAndExperts({ cards, experts }: { cards: CardsDoc; experts: ExpertsDoc }) {
  const shown = cards.groups.reduce((sum, g) => sum + g.cards.length, 0);
  const comparison = cards.comparison;
  return <CollapsibleSection id="retro-cards-experts" title="Cards and experts" summary={`${count(shown, "card")} · ${count(experts.picks.length, "expert pick")}`}>
    <h3>Cards by Swipe</h3>
    {cards.groups.length === 0 ? <p className="retro-empty">No Shortlist cards were shown for this Gameweek.</p> : <ul className="retro-list trend-list">
      {cards.groups.map((g) => <li key={g.cite} className="trend-card">
        <strong>{g.label}</strong>
        <span>{count(g.cards.length, "card")} · {g.actual} points{g.projected === null ? "" : ` against ${g.projected} projected`}</span>
        <span className="metric-detail">{g.cards.map((c) => `${c.name} ${c.actual}`).join(" · ")}</span>
      </li>)}
    </ul>}
    <section className="cards-comparison">
      <h3>Curated cards against code&apos;s top 8</h3>
      {comparison.available ? <>
        <dl className="retro-metrics cards-sides">
          <Side title="Curated cards" side={comparison.curated} />
          <Side title="Code's top 8" side={comparison.code} />
        </dl>
        <p className="metric-detail">{count(comparison.both, "player")} in both. Bench cards are left out: code&apos;s top 8 are transfer targets only.</p>
      </> : <p className="retro-empty">{comparison.reason}</p>}
    </section>
    <h3>Expert picks this Gameweek</h3>
    {experts.notice && <p className="metric-detail">No expert input: {experts.notice}</p>}
    {experts.picks.length === 0 ? (!experts.notice && <p className="retro-empty">No expert picks were researched for this Gameweek.</p>) : <div className="retro-table-wrap" role="region" aria-label="Expert picks table" tabIndex={0}>
      <table className="retro-table" aria-label="Expert picks this Gameweek">
        <thead><tr><th scope="col">Player</th><th scope="col">Expert</th><th scope="col">Check</th><th scope="col">Points</th></tr></thead>
        <tbody>{experts.picks.map((p, i) => <tr key={`${p.expert}-${p.name}-${i}`}>
          <th scope="row">{p.name}</th>
          <td>{p.link ? <a href={p.link} target="_blank" rel="noreferrer">{p.expert}</a> : p.expert}{p.publisher && <span className="metric-detail"> {p.publisher}</span>}</td>
          <td>{p.kept ? "Kept" : <>Dropped{p.why && <span className="metric-detail"> {p.why}</span>}</>}</td>
          <td>{p.actual ?? "—"}</td>
        </tr>)}</tbody>
      </table>
    </div>}
    {experts.records.length > 0 && <>
      <h3>Expert season records</h3>
      <p className="metric-detail">Shown for you to read. These records do not change how much any expert counts.</p>
      <div className="retro-table-wrap" role="region" aria-label="Expert season records table" tabIndex={0}>
        <table className="retro-table" aria-label="Expert season records">
          <thead><tr><th scope="col">Expert</th><th scope="col">Gameweeks</th><th scope="col">Kept picks</th><th scope="col">Dropped picks</th></tr></thead>
          <tbody>{experts.records.map((r) => <tr key={r.expert}>
            <th scope="row">{r.expert}{r.publisher && <span className="metric-detail"> {r.publisher}</span>}</th>
            <td>{r.gameweeks.length}</td><td>{tally(r.kept)}</td><td>{tally(r.dropped)}</td>
          </tr>)}</tbody>
        </table>
      </div>
    </>}
  </CollapsibleSection>;
}
