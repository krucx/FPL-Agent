import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, api } from "../api";
import { afterMutation, invalidate, setQueryData, useQuery } from "../data/query";
import { CollapsibleSection } from "../ui/CollapsibleSection";
import { ProgressIndicator, type ProgressInfo } from "../ui/ProgressIndicator";
import { LoadError } from "../ui/LoadError";
import { BaselineComparison, type BaselineDoc } from "./BaselineComparison";
import { Decisions, type DecisionDoc } from "./Decisions";
import "./retro.css";
import { BusyButton } from "../ui/ActionProgress";

type SeasonActual = { gameweek: number; actual_points: number };
type TrendRow = SeasonActual & { projected_points: number | null; projection_delta: number | null };
type Review = TrendRow & { bench_points: number; captain: { chosen: number | null; best: number | null; points_lost: number | null; chosen_name?: string | null; best_name?: string | null }; hit: { cost: number; gain: number | null }; chip: { name: string; points: number | null; team_points: number; vs_projection: number | null } | null; decisions?: DecisionDoc; baseline_comparison?: BaselineDoc; reviewed_at?: string | null; lessons?: Lesson[]; swipe_summary?: Record<string, number>; narrative: { went_well: string[]; went_wrong: string[]; improve: string[]; source: string } };
type Lesson = { id: string; scope: string; target: number; factor: number; evidence_gws: number; expires_gw: number; enabled: boolean; note: string };
type State = "done" | "review" | "generating" | "ready" | "not_final" | "not_eligible";
type Status = { state: State; job_id: string | null };
const STATUS_POLL_MS = 2000;
const positionNames: Record<number, string> = { 1: "GK", 2: "DEF", 3: "MID", 4: "FWD" };

function lessonTargetName(lesson: Lesson) {
  return lesson.scope === "position" ? positionNames[lesson.target] ?? `Position ${lesson.target}` : `${lesson.scope} ${lesson.target}`;
}

// The Workflow's Retrospective stage for one Gameweek, with the season trend and Lessons.
export function RetrospectivePage({ gameweek, onChanged }: { gameweek: number | null; onChanged?: () => void }) {
  const saved = useQuery<{ retrospectives: Review[]; lessons: Lesson[]; lessons_enabled?: boolean; auto_error: string | null }>("/retrospectives");
  // Saved reports stay readable when FPL cannot be asked about this Gameweek.
  const statusQuery = useQuery<Status>(gameweek === null ? null : `/retrospectives/${gameweek}`);
  const seasonActuals = useQuery<SeasonActual[]>("/retrospectives/season-actuals");
  const reviews = saved.data?.retrospectives ?? [];
  const lessons = saved.data?.lessons ?? [];
  const lessonsOn = saved.data?.lessons_enabled ?? true;
  const status = statusQuery.data ?? null;
  const loading = saved.data === undefined && saved.error === undefined;
  const [actionError, setError] = useState("");
  const error = actionError || statusQuery.error?.message || saved.data?.auto_error || (!saved.data && saved.error?.message) || "";
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [starting, setStarting] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const [jobProgress, setJobProgress] = useState<ProgressInfo | null>(null);
  useEffect(() => { if (status?.job_id) setJobId(status.job_id); }, [status?.job_id]);

  const refreshSaved = saved.refresh;
  const refreshStatus = statusQuery.refresh;
  const refreshSeasonActuals = seasonActuals.refresh;
  const refresh = useCallback(async () => {
    setError("");
    await Promise.allSettled([refreshSaved(), refreshStatus(), refreshSeasonActuals()]);
  }, [refreshSaved, refreshStatus, refreshSeasonActuals]);
  const load = () => { void refresh(); };

  // Generation that started without this screen (after final results, or a restart).
  useEffect(() => {
    if (status?.state !== "generating" || jobId) return;
    const timer = window.setTimeout(() => void refresh().then(() => onChanged?.()), STATUS_POLL_MS);
    return () => window.clearTimeout(timer);
  }, [status, jobId, refresh]);

  useEffect(() => {
    if (!jobId) return;
    let timer: number;
    let cancelled = false;
    const poll = async () => {
      try {
        const job = await api<{ status: string; progress: ProgressInfo; error?: string }>(`/retrospective-jobs/${jobId}`);
        if (cancelled) return;
        setJobProgress(job.progress);
        if (job.status === "done") { await afterMutation("retrospective"); setJobId(null); onChanged?.(); }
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
    setStarting(true);
    try {
      const job = await api<{ job_id: string }>(`/retrospectives/${gameweek}`, { method: "POST" });
      setJobProgress({ stage: "fetch results", context: "Getting the final scores and your decisions.", percent: 0, state: "running" });
      setJobId(job.job_id);
    } catch (e) {
      // The Gameweek in play has no results yet: that is a wait, not a failure.
      const detail = e instanceof ApiError ? (e.detail as { code?: string; message?: string } | null) : null;
      if (detail?.code === "not_finished" && detail.message) setNotice(detail.message);
      else setError(detail?.message ?? (e as Error).message);
    } finally { setStarting(false); }
  }
  async function done() {
    setBusy(true);
    setError("");
    try {
      await api(`/retrospectives/${gameweek}/done`, { method: "POST" });
      await afterMutation("retrospective");
      onChanged?.();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  async function toggle(lesson: Lesson) {
    try {
      const updated = await api<Lesson>(`/lessons/${lesson.id}`, { method: "PUT", body: { enabled: !lesson.enabled } });
      setQueryData<NonNullable<typeof saved.data>>("/retrospectives", (current) => {
        if (!current) return current;
        const next = current.lessons.map((x) => x.id === lesson.id ? updated : x);
        // The backend keeps the Settings value this way.
        return { ...current, lessons: next, lessons_enabled: next.every((x) => x.enabled) };
      });
      void invalidate(["/settings"]);
    } catch (e) { setError((e as Error).message); }
  }
  const report = reviews.find((x) => x.gameweek === gameweek);
  const actualOnly = !report ? seasonActuals.data?.find((x) => x.gameweek === gameweek) : undefined;
  const trendByGameweek = new Map<number, TrendRow>();
  for (const actual of seasonActuals.data ?? []) {
    trendByGameweek.set(actual.gameweek, { ...actual, projected_points: null, projection_delta: null });
  }
  for (const review of reviews) trendByGameweek.set(review.gameweek, review);
  const trend = [...trendByGameweek.values()].sort((a, b) => a.gameweek - b.gameweek);
  // A report lists the Lessons it generated; each switch shows that Lesson's current value.
  const shownLessons = report?.lessons?.map((x) => ({ ...x, enabled: lessons.find((live) => live.id === x.id)?.enabled ?? x.enabled })) ?? lessons;
  return <section className="retro-page" aria-labelledby="retrospective-title">
    <header className="retro-heading">
      <div><p className="eyebrow">LEARN FROM THE SEASON</p><h2 id="retrospective-title">Retrospective</h2><p>See how each Gameweek compared with the projection and Plan.</p></div>
      {status?.state === "ready" && <BusyButton className="button-primary retro-run" busy={starting || Boolean(jobId)} busyLabel="Retrospective running…" onClick={() => void runRetrospective()}>{`Run Retrospective for Gameweek ${gameweek}`}</BusyButton>}
    </header>
    {error && <LoadError message={error} onRetry={load} label="Retrospective is unavailable" />}
    {notice && <p className="retro-notice" role="status">{notice}</p>}
    {jobProgress && <ProgressIndicator progress={jobProgress} />}
    {status?.state === "not_final" && <p className="retro-notice" role="status">Available when Gameweek {gameweek} finishes.</p>}
    {status?.state === "not_eligible" && !actualOnly && !report && <p className="panel">No choices were recorded for Gameweek {gameweek}, so there is nothing to review.</p>}
    {status?.state === "ready" && !jobId && <p className="panel">Gameweek {gameweek} has final results. Its Retrospective is pending.</p>}
    {status?.state === "generating" && !jobProgress && <p className="panel" role="status">Generating the Retrospective for Gameweek {gameweek}…</p>}
    {status?.state === "review" && <div className="panel retro-review">
      <p><strong>Pending review.</strong> Check the choices and Lessons for Gameweek {gameweek}, then select Done.</p>
      <button type="button" className="button-primary" disabled={busy} onClick={() => void done()}>Done</button>
    </div>}
    {status?.state === "done" && <p className="panel" role="status">Reviewed on {report?.reviewed_at ? new Date(report.reviewed_at).toLocaleDateString() : "an earlier visit"}.</p>}
    <CollapsibleSection id="retro-season-trend" title="Season trend" summary={`${trend.length} Gameweeks`}>
      {loading ? <p role="status">Loading retrospective…</p> : trend.length === 0 ? <p className="retro-empty">No finished Gameweeks to review yet.</p> : <div className="retro-table-wrap" role="region" aria-label="Season trend table" tabIndex={0}><table className="retro-table"><caption className="sr-only">Season points compared with projection</caption><thead><tr><th scope="col">Gameweek</th><th scope="col">Projected</th><th scope="col">Actual</th><th scope="col">Difference</th></tr></thead><tbody>{trend.map((x) => <tr key={x.gameweek}><th scope="row">GW {x.gameweek}</th><td>{x.projected_points ?? "—"}</td><td>{x.actual_points}</td><td className={x.projection_delta !== null && x.projection_delta >= 0 ? "delta-positive" : ""}>{x.projection_delta === null ? "—" : `${x.projection_delta > 0 ? "+" : ""}${x.projection_delta}`}</td></tr>)}</tbody></table></div>}
    </CollapsibleSection>
    {actualOnly && <CollapsibleSection id={`retro-gameweek-${actualOnly.gameweek}`} title={`Gameweek ${actualOnly.gameweek} · Points`} summary={`${actualOnly.actual_points} actual points`}>
      <dl className="retro-metrics"><div><dt>Actual</dt><dd>{actualOnly.actual_points}</dd></div></dl>
    </CollapsibleSection>}
    <div className="retro-reviews" role="group" aria-label="Gameweek reviews">
      {reviews.filter((x) => x.gameweek === gameweek).map((x) => <CollapsibleSection id={`retro-gameweek-${x.gameweek}`} title={`Gameweek ${x.gameweek} · Points and decisions`} summary={`${x.actual_points} actual points`} key={x.gameweek}>
        <dl className="retro-metrics">
          {x.projected_points !== null && <div><dt>Projected</dt><dd>{x.projected_points}</dd></div>}
          <div><dt>Actual</dt><dd>{x.actual_points}</dd></div>
          {x.projection_delta !== null && <div><dt>Difference</dt><dd className={x.projection_delta >= 0 ? "delta-positive" : ""}>{`${x.projection_delta > 0 ? "+" : ""}${x.projection_delta}`}</dd></div>}
          <div><dt>Bench points</dt><dd>{x.bench_points}</dd></div><div><dt>Captain</dt><dd>{x.captain.chosen_name ?? x.captain.chosen ?? "—"}<span className="metric-detail"> best {x.captain.best_name ?? x.captain.best ?? "—"} · {x.captain.points_lost ?? "—"} lost</span></dd></div><div><dt>Hit cost</dt><dd>{x.hit.cost}<span className="metric-detail"> · transfer gain {x.hit.gain ?? "—"}</span></dd></div>
          <div><dt>Chip outcome</dt><dd>{x.chip ? `${x.decisions?.actual.chip ?? x.chip.name} · ${x.chip.team_points} team points${x.chip.points === null ? "" : ` · ${x.chip.points} chip points`}${x.chip.vs_projection === null ? "" : ` · ${x.chip.vs_projection > 0 ? "+" : ""}${x.chip.vs_projection} vs projection`}` : "No chip"}</dd></div>
        </dl>
        {x.projected_points !== null && x.decisions && x.decisions.plan_status !== "applied" && <p className="metric-detail">Projected is for the agent&apos;s Plan; Actual is your FPL result.</p>}
        {x.decisions?.plan_status !== "no_plan" && x.baseline_comparison && <BaselineComparison comparison={x.baseline_comparison} />}
        <section className="owner-decisions"><h3>Choices</h3>
          {x.decisions ? <Decisions decisions={x.decisions} /> : <p>Decision comparison is not available for this Gameweek.</p>}
          {x.swipe_summary && <p>Shortlist reactions: {Object.entries(x.swipe_summary).map(([decision, count]) => `${decision} ${count}`).join(", ") || "none"}.</p>}
        </section>
        <section className="retro-narrative"><h3>Review notes</h3><p className="narrative-source">Source: {x.narrative.source}</p>
          {x.narrative.went_well.map((line, i) => <p key={`well-${i}`}><strong>Went well</strong> {line}</p>)}{x.narrative.went_wrong.map((line, i) => <p key={`wrong-${i}`}><strong>Went wrong</strong> {line}</p>)}{x.narrative.improve.map((line, i) => <p key={`improve-${i}`}><strong>To improve</strong> {line}</p>)}
        </section>
      </CollapsibleSection>)}
    </div>
    <CollapsibleSection id="retro-lessons" title="Lessons" summary={`${shownLessons.length} Lesson${shownLessons.length === 1 ? "" : "s"}`}>
      <p className="retro-lessons-setting">Lessons are {lessonsOn ? "on: they adjust later Plans without individual approval." : "off: they do not change later Plans."} <Link to="/settings/ai">Change in Settings</Link></p>
      {shownLessons.length === 0 ? <p className="retro-empty panel">No Lessons have enough evidence yet.</p> : <div className="lesson-list">{shownLessons.map((x) => <article className="lesson-card panel" key={x.id}>
        <div className="lesson-copy"><h3>{lessonTargetName(x)} <span>{(x.factor * 100).toFixed(0)}% adjustment</span></h3><p>{x.note}</p><ul><li>{x.evidence_gws} Gameweeks of evidence</li><li>Expires after Gameweek {x.expires_gw}</li></ul></div>
        <label className="lesson-toggle"><span>{x.enabled ? "On" : "Off"}</span><input type="checkbox" role="switch" aria-label="Apply Lesson" checked={x.enabled} onChange={() => void toggle(x)} /><span className="switch-track" aria-hidden="true"><span /></span></label>
      </article>)}</div>}
    </CollapsibleSection>
  </section>;
}
