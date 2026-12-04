import { useEffect, useState } from "react";
import { api } from "../api";
import "./retro.css";

type Review = { gameweek: number; actual_points: number; projected_points: number | null; projection_delta: number | null; bench_points: number; captain: { chosen: number | null; best: number | null; points_lost: number | null }; hit: { cost: number; gain: number | null }; chip: { name: string; points: number | null; team_points: number; vs_projection: number | null } | null; decision_comparison?: { captain: { changed: boolean } | null; transfers: { changed: boolean } }; swipe_summary?: Record<string, number>; players?: { player_id: number; name: string; position: number | null; projected_points: number; actual_points: number; delta: number }[]; narrative: { went_well: string[]; went_wrong: string[]; improve: string[]; source: string } };
type Lesson = { id: string; scope: string; target: number; factor: number; evidence_gws: number; expires_gw: number; enabled: boolean; note: string };
const positionNames: Record<number, string> = { 1: "GK", 2: "DEF", 3: "MID", 4: "FWD" };

function lessonTargetName(lesson: Lesson) {
  return lesson.scope === "position" ? positionNames[lesson.target] ?? `Position ${lesson.target}` : `${lesson.scope} ${lesson.target}`;
}

export function RetrospectivePage() {
  const [reviews, setReviews] = useState<Review[]>([]);
  const [lessons, setLessons] = useState<Lesson[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const load = () => api<{ retrospectives: Review[]; lessons: Lesson[]; auto_error: string | null }>("/retrospectives").then((x) => { setReviews(x.retrospectives); setLessons(x.lessons); setError(x.auto_error ?? ""); }).catch((e: Error) => setError(e.message)).finally(() => setLoading(false));
  useEffect(() => { void load(); }, []);
  async function runLatest() {
    setError("");
    try {
      const options = await api<{ gameweek: number | null }>("/preferences/options");
      if (options.gameweek === null) throw new Error("Fetch a Snapshot first.");
      await api(`/retrospectives/${Math.max(1, options.gameweek - 1)}`, { method: "POST" });
      setLoading(true);
      await load();
    } catch (e) { setError((e as Error).message); }
  }
  async function toggle(lesson: Lesson) {
    try {
      const updated = await api<Lesson>(`/lessons/${lesson.id}`, { method: "PUT", body: { enabled: !lesson.enabled } });
      setLessons((current) => current.map((x) => x.id === lesson.id ? updated : x));
    } catch (e) { setError((e as Error).message); }
  }
  return <section className="retro-page" aria-labelledby="retrospective-title">
    <header className="retro-heading">
      <div><p className="eyebrow">LEARN FROM THE SEASON</p><h1 id="retrospective-title">Retrospective</h1><p>See how each Gameweek compared with the projection and Plan.</p></div>
      <button className="button-secondary retro-run" onClick={() => void runLatest()}>Run latest finished Gameweek</button>
    </header>
    {error && <p className="retro-error" role="alert">{error}</p>}
    <section className="retro-trend panel" aria-labelledby="trend-title">
      <div className="section-heading"><div><p className="eyebrow">SEASON OVERVIEW</p><h2 id="trend-title">Season trend</h2></div><span className="trend-count">{reviews.length} Gameweeks</span></div>
      {loading ? <p role="status">Loading retrospective…</p> : reviews.length === 0 ? <p className="retro-empty">No finished Gameweeks to review yet.</p> : <div className="retro-table-wrap" role="region" aria-label="Season trend table" tabIndex={0}><table className="retro-table"><caption className="sr-only">Season points compared with projection</caption><thead><tr><th scope="col">Gameweek</th><th scope="col">Projected</th><th scope="col">Actual</th><th scope="col">Difference</th></tr></thead><tbody>{reviews.map((x) => <tr key={x.gameweek}><th scope="row">GW {x.gameweek}</th><td>{x.projected_points ?? "—"}</td><td>{x.actual_points}</td><td className={x.projection_delta !== null && x.projection_delta >= 0 ? "delta-positive" : ""}>{x.projection_delta === null ? "—" : `${x.projection_delta > 0 ? "+" : ""}${x.projection_delta}`}</td></tr>)}</tbody></table></div>}
    </section>
    <div className="retro-reviews" aria-label="Gameweek reviews">
      {reviews.map((x) => <article className="retro-card panel" key={x.gameweek}>
        <header className="retro-card-heading"><div><p className="eyebrow">GAMEWEEK {x.gameweek}</p><h2>Points and decisions</h2></div><div className="points-summary"><strong>{x.actual_points}</strong><span>actual points</span></div></header>
        <dl className="retro-metrics">
          <div><dt>Projected</dt><dd>{x.projected_points ?? "—"}</dd></div><div><dt>Actual</dt><dd>{x.actual_points}</dd></div><div><dt>Difference</dt><dd className={x.projection_delta !== null && x.projection_delta >= 0 ? "delta-positive" : ""}>{x.projection_delta === null ? "—" : `${x.projection_delta > 0 ? "+" : ""}${x.projection_delta}`}</dd></div>
          <div><dt>Bench points</dt><dd>{x.bench_points}</dd></div><div><dt>Captain</dt><dd>{x.captain.chosen ?? "—"}<span className="metric-detail"> best {x.captain.best ?? "—"} · {x.captain.points_lost ?? "—"} lost</span></dd></div><div><dt>Hit cost</dt><dd>{x.hit.cost}<span className="metric-detail"> · transfer gain {x.hit.gain ?? "—"}</span></dd></div>
          <div><dt>Chip outcome</dt><dd>{x.chip ? `${x.chip.name} · ${x.chip.team_points} team points${x.chip.points === null ? "" : ` · ${x.chip.points} chip points`}${x.chip.vs_projection === null ? "" : ` · ${x.chip.vs_projection > 0 ? "+" : ""}${x.chip.vs_projection} vs projection`}` : "No chip"}</dd></div>
        </dl>
        <section className="owner-decisions"><h3>What you did</h3>
          {x.decision_comparison ? <p>Captain {x.decision_comparison.captain?.changed ? "changed from the Plan" : "matched the Plan"}; transfers {x.decision_comparison.transfers.changed ? "changed" : "matched the Plan"}.</p> : <p>Decision comparison is not available for this Gameweek.</p>}
          {x.swipe_summary && <p>Shortlist reactions: {Object.entries(x.swipe_summary).map(([decision, count]) => `${decision} ${count}`).join(", ") || "none"}.</p>}
        </section>
        {x.players && x.players.length > 0 && <details className="player-projections"><summary>Player projections</summary><div className="retro-table-wrap" role="region" aria-label="Player projections table" tabIndex={0}><table className="retro-table"><thead><tr><th scope="col">Player</th><th scope="col">Projected</th><th scope="col">Actual</th><th scope="col">Difference</th></tr></thead><tbody>{x.players.map((p) => <tr key={p.player_id}><th scope="row">{p.name}</th><td>{p.projected_points}</td><td>{p.actual_points}</td><td>{p.delta}</td></tr>)}</tbody></table></div></details>}
        <section className="retro-narrative"><h3>Review notes</h3><p className="narrative-source">Source: {x.narrative.source}</p>
          {x.narrative.went_well.map((line, i) => <p key={`well-${i}`}><strong>Went well</strong> {line}</p>)}{x.narrative.went_wrong.map((line, i) => <p key={`wrong-${i}`}><strong>Went wrong</strong> {line}</p>)}{x.narrative.improve.map((line, i) => <p key={`improve-${i}`}><strong>To improve</strong> {line}</p>)}
        </section>
      </article>)}
    </div>
    <section className="lessons-section" aria-labelledby="lessons-title"><div className="section-heading"><div><p className="eyebrow">LEARNING</p><h2 id="lessons-title">Lessons</h2></div></div>
      {lessons.length === 0 ? <p className="retro-empty panel">No Lessons have enough evidence yet.</p> : <div className="lesson-list">{lessons.map((x) => <article className="lesson-card panel" key={x.id}>
        <div className="lesson-copy"><h3>{lessonTargetName(x)} <span>{(x.factor * 100).toFixed(0)}% adjustment</span></h3><p>{x.note}</p><ul><li>{x.evidence_gws} Gameweeks of evidence</li><li>Expires after Gameweek {x.expires_gw}</li></ul></div>
        <label className="lesson-toggle"><span>{x.enabled ? "On" : "Off"}</span><input type="checkbox" role="switch" aria-label="Apply Lesson" checked={x.enabled} onChange={() => void toggle(x)} /><span className="switch-track" aria-hidden="true"><span /></span></label>
      </article>)}</div>}
    </section>
  </section>;
}
