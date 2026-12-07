import { useEffect, useState } from "react";
import { ApiError, api } from "../api";
import { CollapsibleSection } from "../ui/CollapsibleSection";
import { ProgressIndicator, type ProgressInfo } from "../ui/ProgressIndicator";
import { LoadError } from "../ui/LoadError";
import "./retro.css";

type Review = { gameweek: number; actual_points: number; projected_points: number | null; projection_delta: number | null; bench_points: number; captain: { chosen: number | null; best: number | null; points_lost: number | null }; hit: { cost: number; gain: number | null }; chip: { name: string; points: number | null; team_points: number; vs_projection: number | null } | null; decision_comparison?: { captain: { changed: boolean } | null; transfers: { changed: boolean } }; swipe_summary?: Record<string, number>; players?: { player_id: number; name: string; position: number | null; projected_points: number; actual_points: number; delta: number }[]; narrative: { went_well: string[]; went_wrong: string[]; improve: string[]; source: string } };
type Lesson = { id: string; scope: string; target: number; factor: number; evidence_gws: number; expires_gw: number; enabled: boolean; note: string };
const positionNames: Record<number, string> = { 1: "GK", 2: "DEF", 3: "MID", 4: "FWD" };

function lessonTargetName(lesson: Lesson) {
  return lesson.scope === "position" ? positionNames[lesson.target] ?? `Position ${lesson.target}` : `${lesson.scope} ${lesson.target}`;
}

// The Workflow's Retrospective stage for one Gameweek, with the season trend and Lessons.
export function RetrospectivePage({ gameweek, runnable = false }: { gameweek: number | null; runnable?: boolean }) {
  const [reviews, setReviews] = useState<Review[]>([]);
  const [lessons, setLessons] = useState<Lesson[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(true);
  const [jobId, setJobId] = useState<string | null>(null);
  const [jobProgress, setJobProgress] = useState<ProgressInfo | null>(null);
  const load = () => { setLoading(true); void api<{ retrospectives: Review[]; lessons: Lesson[]; auto_error: string | null }>("/retrospectives").then((x) => { setReviews(x.retrospectives); setLessons(x.lessons); setError(x.auto_error ?? ""); }).catch((e: Error) => setError(e.message)).finally(() => setLoading(false)); };
  useEffect(() => { void load(); }, []);
  useEffect(() => {
    if (!jobId) return;
    let timer: number;
    let cancelled = false;
    const poll = async () => {
      try {
        const job = await api<{ status: string; progress: ProgressInfo; error?: string }>(`/retrospective-jobs/${jobId}`);
        if (cancelled) return;
        setJobProgress(job.progress);
        if (job.status === "done") { setJobId(null); setLoading(true); await load(); }
        else if (job.status === "failed") { setError(job.error ?? "Retrospective failed."); setJobId(null); }
        else timer = window.setTimeout(poll, 1000);
      } catch (e) { if (!cancelled) { setError((e as Error).message); setJobId(null); } }
    };
    void poll();
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [jobId]);
  async function runRetrospective() {
    setError("");
    setNotice("");
    try {
      const job = await api<{ job_id: string }>(`/retrospectives/${gameweek}`, { method: "POST" });
      setJobProgress({ stage: "fetch results", context: "Getting the final scores and your decisions.", percent: 0, state: "running" });
      setJobId(job.job_id);
    } catch (e) {
      // The Gameweek in play has no results yet: that is a wait, not a failure.
      const detail = e instanceof ApiError ? (e.detail as { code?: string; message?: string } | null) : null;
      if (detail?.code === "not_finished" && detail.message) setNotice(detail.message);
      else setError((e as Error).message);
    }
  }
  async function toggle(lesson: Lesson) {
    try {
      const updated = await api<Lesson>(`/lessons/${lesson.id}`, { method: "PUT", body: { enabled: !lesson.enabled } });
      setLessons((current) => current.map((x) => x.id === lesson.id ? updated : x));
    } catch (e) { setError((e as Error).message); }
  }
  return <section className="retro-page" aria-labelledby="retrospective-title">
    <header className="retro-heading">
      <div><p className="eyebrow">LEARN FROM THE SEASON</p><h2 id="retrospective-title">Retrospective</h2><p>See how each Gameweek compared with the projection and Plan.</p></div>
      {runnable && !loading && !reviews.some((x) => x.gameweek === gameweek) && <button className="button-secondary retro-run" disabled={Boolean(jobId)} onClick={() => void runRetrospective()}>{jobId ? "Retrospective running…" : `Run Retrospective for Gameweek ${gameweek}`}</button>}
    </header>
    {error && <LoadError message={error} onRetry={load} label="Retrospective is unavailable" />}
    {notice && <p className="retro-notice" role="status">{notice}</p>}
    {jobProgress && <ProgressIndicator progress={jobProgress} />}
    <CollapsibleSection id="retro-season-trend" title="Season trend" summary={`${reviews.length} Gameweeks`}>
      {loading ? <p role="status">Loading retrospective…</p> : reviews.length === 0 ? <p className="retro-empty">No finished Gameweeks to review yet.</p> : <div className="retro-table-wrap" role="region" aria-label="Season trend table" tabIndex={0}><table className="retro-table"><caption className="sr-only">Season points compared with projection</caption><thead><tr><th scope="col">Gameweek</th><th scope="col">Projected</th><th scope="col">Actual</th><th scope="col">Difference</th></tr></thead><tbody>{reviews.map((x) => <tr key={x.gameweek}><th scope="row">GW {x.gameweek}</th><td>{x.projected_points ?? "—"}</td><td>{x.actual_points}</td><td className={x.projection_delta !== null && x.projection_delta >= 0 ? "delta-positive" : ""}>{x.projection_delta === null ? "—" : `${x.projection_delta > 0 ? "+" : ""}${x.projection_delta}`}</td></tr>)}</tbody></table></div>}
    </CollapsibleSection>
    <div className="retro-reviews" role="group" aria-label="Gameweek reviews">
      {reviews.filter((x) => x.gameweek === gameweek).map((x) => <CollapsibleSection id={`retro-gameweek-${x.gameweek}`} title={`Gameweek ${x.gameweek} · Points and decisions`} summary={`${x.actual_points} actual points`} key={x.gameweek}>
        <dl className="retro-metrics">
          <div><dt>Projected</dt><dd>{x.projected_points ?? "—"}</dd></div><div><dt>Actual</dt><dd>{x.actual_points}</dd></div><div><dt>Difference</dt><dd className={x.projection_delta !== null && x.projection_delta >= 0 ? "delta-positive" : ""}>{x.projection_delta === null ? "—" : `${x.projection_delta > 0 ? "+" : ""}${x.projection_delta}`}</dd></div>
          <div><dt>Bench points</dt><dd>{x.bench_points}</dd></div><div><dt>Captain</dt><dd>{x.captain.chosen ?? "—"}<span className="metric-detail"> best {x.captain.best ?? "—"} · {x.captain.points_lost ?? "—"} lost</span></dd></div><div><dt>Hit cost</dt><dd>{x.hit.cost}<span className="metric-detail"> · transfer gain {x.hit.gain ?? "—"}</span></dd></div>
          <div><dt>Chip outcome</dt><dd>{x.chip ? `${x.chip.name} · ${x.chip.team_points} team points${x.chip.points === null ? "" : ` · ${x.chip.points} chip points`}${x.chip.vs_projection === null ? "" : ` · ${x.chip.vs_projection > 0 ? "+" : ""}${x.chip.vs_projection} vs projection`}` : "No chip"}</dd></div>
        </dl>
        <section className="owner-decisions"><h3>What you did</h3>
          {x.decision_comparison ? <p>Captain {x.decision_comparison.captain?.changed ? "changed from the Plan" : "matched the Plan"}; transfers {x.decision_comparison.transfers.changed ? "changed" : "matched the Plan"}.</p> : <p>Decision comparison is not available for this Gameweek.</p>}
          {x.swipe_summary && <p>Shortlist reactions: {Object.entries(x.swipe_summary).map(([decision, count]) => `${decision} ${count}`).join(", ") || "none"}.</p>}
        </section>
        {x.players && x.players.length > 0 && <CollapsibleSection id={`retro-players-${x.gameweek}`} title="Player projections"><div className="retro-table-wrap" role="region" aria-label="Player projections table" tabIndex={0}><table className="retro-table"><thead><tr><th scope="col">Player</th><th scope="col">Projected</th><th scope="col">Actual</th><th scope="col">Difference</th></tr></thead><tbody>{x.players.map((p) => <tr key={p.player_id}><th scope="row">{p.name}</th><td>{p.projected_points}</td><td>{p.actual_points}</td><td>{p.delta}</td></tr>)}</tbody></table></div></CollapsibleSection>}
        <section className="retro-narrative"><h3>Review notes</h3><p className="narrative-source">Source: {x.narrative.source}</p>
          {x.narrative.went_well.map((line, i) => <p key={`well-${i}`}><strong>Went well</strong> {line}</p>)}{x.narrative.went_wrong.map((line, i) => <p key={`wrong-${i}`}><strong>Went wrong</strong> {line}</p>)}{x.narrative.improve.map((line, i) => <p key={`improve-${i}`}><strong>To improve</strong> {line}</p>)}
        </section>
      </CollapsibleSection>)}
    </div>
    <CollapsibleSection id="retro-lessons" title="Lessons" summary={`${lessons.length} active Lesson${lessons.length === 1 ? "" : "s"}`}>
      {lessons.length === 0 ? <p className="retro-empty panel">No Lessons have enough evidence yet.</p> : <div className="lesson-list">{lessons.map((x) => <article className="lesson-card panel" key={x.id}>
        <div className="lesson-copy"><h3>{lessonTargetName(x)} <span>{(x.factor * 100).toFixed(0)}% adjustment</span></h3><p>{x.note}</p><ul><li>{x.evidence_gws} Gameweeks of evidence</li><li>Expires after Gameweek {x.expires_gw}</li></ul></div>
        <label className="lesson-toggle"><span>{x.enabled ? "On" : "Off"}</span><input type="checkbox" role="switch" aria-label="Apply Lesson" checked={x.enabled} onChange={() => void toggle(x)} /><span className="switch-track" aria-hidden="true"><span /></span></label>
      </article>)}</div>}
    </CollapsibleSection>
  </section>;
}
