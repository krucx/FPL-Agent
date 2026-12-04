import { useEffect, useState } from "react";
import { api } from "../api";

type Review = { gameweek: number; actual_points: number; projected_points: number | null; projection_delta: number | null; bench_points: number; captain: { chosen: number | null; best: number | null; points_lost: number | null }; hit: { cost: number; gain: number | null }; chip: { name: string; points: number | null; team_points: number; vs_projection: number | null } | null; decision_comparison?: { captain: { changed: boolean } | null; transfers: { changed: boolean } }; swipe_summary?: Record<string, number>; players?: { player_id: number; name: string; position: number | null; projected_points: number; actual_points: number; delta: number }[]; narrative: { went_well: string[]; went_wrong: string[]; improve: string[]; source: string } };
type Lesson = { id: string; scope: string; target: number; factor: number; evidence_gws: number; expires_gw: number; enabled: boolean; note: string };

export function RetrospectivePage() {
  const [reviews, setReviews] = useState<Review[]>([]);
  const [lessons, setLessons] = useState<Lesson[]>([]);
  const [error, setError] = useState("");
  const load = () => api<{ retrospectives: Review[]; lessons: Lesson[]; auto_error: string | null }>("/retrospectives").then((x) => { setReviews(x.retrospectives); setLessons(x.lessons); setError(x.auto_error ?? ""); }).catch((e: Error) => setError(e.message));
  useEffect(() => { void load(); }, []);
  async function runLatest() {
    setError("");
    try {
      const options = await api<{ gameweek: number | null }>("/preferences/options");
      if (options.gameweek === null) throw new Error("Fetch a Snapshot first.");
      await api(`/retrospectives/${Math.max(1, options.gameweek - 1)}`, { method: "POST" });
      await load();
    } catch (e) { setError((e as Error).message); }
  }
  async function toggle(lesson: Lesson) {
    const updated = await api<Lesson>(`/lessons/${lesson.id}`, { method: "PUT", body: { enabled: !lesson.enabled } });
    setLessons(lessons.map((x) => x.id === lesson.id ? updated : x));
  }
  return <section className="retro">
    <h2>Retrospective</h2>
    <p>Review final Gameweek points against the Plan and track results across the season.</p>
    <button onClick={() => void runLatest()}>Run latest finished Gameweek</button>
    {error && <p role="alert">{error}</p>}
    <h3>Season trend</h3>
    <table><thead><tr><th>GW</th><th>Actual</th><th>Projected</th><th>Difference</th></tr></thead><tbody>
      {reviews.map((x) => <tr key={x.gameweek}><th>{x.gameweek}</th><td>{x.actual_points}</td><td>{x.projected_points ?? "—"}</td><td>{x.projection_delta ?? "—"}</td></tr>)}
    </tbody></table>
    {reviews.map((x) => <article key={x.gameweek}><h3>Gameweek {x.gameweek}</h3>
      <p>{x.actual_points} points; {x.bench_points} bench points left. Captain {x.captain.chosen ?? "—"}, best {x.captain.best ?? "—"} ({x.captain.points_lost ?? "—"} points lost). Hit cost {x.hit.cost}, transfer gain {x.hit.gain ?? "—"}; {x.chip ? `${x.chip.name} used, ${x.chip.team_points} team points${x.chip.points === null ? "" : `, ${x.chip.points} direct chip points`}${x.chip.vs_projection === null ? "" : ` (${x.chip.vs_projection >= 0 ? "+" : ""}${x.chip.vs_projection} vs projection)`}` : "no chip"}.</p>
      {x.decision_comparison && <p>Compared with the approved Plan: captain {x.decision_comparison.captain?.changed ? "changed" : "matched"}; transfers {x.decision_comparison.transfers.changed ? "changed" : "matched"}.</p>}
      {x.swipe_summary && <p>Swipes: {Object.entries(x.swipe_summary).map(([decision, count]) => `${decision} ${count}`).join(", ") || "none"}.</p>}
      {x.players && x.players.length > 0 && <details><summary>Player projections</summary><table><thead><tr><th>Player</th><th>Projected</th><th>Actual</th><th>Difference</th></tr></thead><tbody>{x.players.map((p) => <tr key={p.player_id}><th>{p.name}</th><td>{p.projected_points}</td><td>{p.actual_points}</td><td>{p.delta}</td></tr>)}</tbody></table></details>}
      <p>Narrative ({x.narrative.source})</p>
      {x.narrative.went_well.map((line, i) => <p key={`well-${i}`}>Went well: {line}</p>)}
      {x.narrative.went_wrong.map((line, i) => <p key={`wrong-${i}`}>Went wrong: {line}</p>)}
      {x.narrative.improve.map((line, i) => <p key={`improve-${i}`}>To improve: {line}</p>)}
    </article>)}
    <h3>Lessons</h3>
    {lessons.length === 0 ? <p>No Lessons have enough evidence yet.</p> : <ul>{lessons.map((x) => <li key={x.id}>
      {x.scope} {x.target}: {(x.factor * 100).toFixed(0)}% adjustment; {x.evidence_gws} GWs evidence; expires GW {x.expires_gw}. <label><input type="checkbox" checked={x.enabled} onChange={() => void toggle(x)} /> Apply Lesson</label>
    </li>)}</ul>}
  </section>;
}
