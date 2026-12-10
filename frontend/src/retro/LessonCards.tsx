import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { setQueryData, useQuery } from "../data/query";
import type { Player } from "../players/search";
import type { Run } from "../preferences/types";
import { CollapsibleSection } from "../ui/CollapsibleSection";
import type { Lesson, LessonListing } from "./lessons";
import "./lessons.css";

const POSITIONS: Record<number, [name: string, many: string]> = {
  1: ["Goalkeeper", "goalkeepers"], 2: ["Defender", "defenders"], 3: ["Midfielder", "midfielders"], 4: ["Forward", "forwards"],
};
const GROUPS = [
  { title: "Favour", hint: "Scoring more than projected. Look here for transfers in.", sign: 1 },
  { title: "Avoid", hint: "Scoring less than projected. Think twice before buying or starting them.", sign: -1 },
];

const headline = (x: Lesson) => `${x.factor > 0 ? "Back" : "Avoid"} ${x.club} ${x.positions.map((p) => POSITIONS[p]![1]).join(" and ")}`;

// The squad after the newest Run: its Plan once FPL has it, otherwise the team the Run read.
function squadIds(run: Run | undefined): number[] | null {
  const plan = run?.plan as { starting_xi?: number[]; bench?: number[]; chip?: string | null } | null | undefined;
  if (run?.apply_outcome?.phase === "verified" && plan?.starting_xi && plan.chip !== "freehit") return [...plan.starting_xi, ...(plan.bench ?? [])];
  return run?.pre_run_team?.player_ids ?? null;
}

export default function LessonCards({ gameweek, listing, onStale }: { gameweek: number | null; listing: LessonListing; onStale: () => void }) {
  const { lessons, lessons_enabled: lessonsOn = true, lessons_gameweek: from = null } = listing;
  const current = from === null || from === gameweek;
  const players = useQuery<{ players: Player[] }>(current && lessons.length ? "/players" : null).data?.players;
  const squad = squadIds(useQuery<Run>(current && lessons.length ? "/runs/latest" : null).data);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [changed, setChanged] = useState<Lesson | null>(null);
  const undo = useRef<HTMLButtonElement>(null);
  const section = useRef<HTMLDivElement>(null);
  const [focusId, setFocusId] = useState("");
  // The pressed button left with its card, so focus follows: to Undo, or after Undo to the card.
  useEffect(() => { if (changed) undo.current?.focus(); }, [changed]);
  useEffect(() => {
    if (!focusId) return;
    const button = document.getElementById(`lesson-action-${focusId}`);
    const closed = button?.closest("details:not([open])")?.querySelector("summary");
    (closed ?? button ?? section.current)?.focus();
    setFocusId("");
  }, [focusId]);

  async function choose(lesson: Lesson, enabled: boolean, undoing = false) {
    setBusy(lesson.id);
    setError("");
    try {
      const updated = await api<Lesson>(`/lessons/${lesson.id}`, { method: "PUT", body: { enabled } });
      setQueryData<LessonListing>("/retrospectives", (now) => now && { ...now, lessons: now.lessons.map((x) => x.id === lesson.id ? updated : x) });
      setChanged(undoing ? null : updated);
      if (undoing) setFocusId(lesson.id);
    } catch (e) {
      setError((e as Error).message);
      onStale();
    } finally { setBusy(""); }
  }

  const owned = (x: Lesson) => squad && players && players
    .filter((p) => squad.includes(p.id) && p.club_name === x.club && x.positions.some((id) => POSITIONS[id]![0] === p.position))
    .map((p) => p.web_name);
  const mineFirst = (a: Lesson, b: Lesson) => Number(Boolean(owned(b)?.length)) - Number(Boolean(owned(a)?.length));

  const card = (x: Lesson) => {
    const mine = owned(x);
    const used = lessonsOn && x.enabled;
    const label = x.enabled ? "Ignore this Lesson" : "Use this Lesson";
    return <li key={x.id}><article className={`lesson-card${used ? "" : " is-unused"}`} aria-labelledby={`lesson-${x.id}`}>
      <h4 id={`lesson-${x.id}`}>{headline(x)}</h4>
      {mine && (mine.length > 0 ? <p className="lesson-mine"><strong>In your team:</strong> {mine.join(", ")}</p> : <p className="metric-detail">None of your players</p>)}
      <p>{x.factor > 0 ? "Above" : "Below"} projection in {x.evidence_gws} of the last 5 Gameweeks: {x.actual} points against {x.projected} projected.</p>
      <p className="lesson-state"><strong>{used ? "Used in your projections" : lessonsOn ? "Ignored" : "Not used"}</strong>{used ? `: ${x.factor > 0 ? "raises" : "lowers"} them by ${Math.round(Math.abs(x.factor) * 100)}%.` : ": your projections stay as they are."}</p>
      {lessonsOn && <button type="button" id={`lesson-action-${x.id}`} className="button-secondary" aria-label={`${label}: ${headline(x)}`} disabled={busy === x.id} onClick={() => void choose(x, !x.enabled)}>{label}</button>}
    </article></li>;
  };

  const active = lessons.filter((x) => x.enabled);
  const ignored = lessons.filter((x) => !x.enabled);
  const summary = !current ? `From Gameweek ${from}` : lessonsOn ? `${active.length} used${ignored.length ? `, ${ignored.length} ignored` : ""}` : "None used";
  return <CollapsibleSection id="retro-lessons" title="Lessons" summary={summary}>
    {!current ? <p>Each final Gameweek replaces the Lessons. <Link className="lesson-link" to={`/?gw=${from}&stage=retrospective`}>See the current Lessons in Gameweek {from}</Link></p> : <div ref={section} tabIndex={-1} className="lesson-groups">
      {lessonsOn
        ? <p>The strongest club trends of the last 5 Gameweeks. Each final Gameweek replaces them. What you choose here changes projections from the next Run, not a Plan already made. <Link className="lesson-link" to="/settings/ai">Ignore all Lessons in Settings</Link></p>
        : <p className="lesson-all-off"><strong>No Lesson is being used.</strong> You chose to ignore all Lessons, so none of these changes projections from the next Run. <Link className="lesson-link" to="/settings/ai">Use Lessons again in Settings</Link></p>}
      {error && <p className="retro-error" role="alert">Not saved: {error}</p>}
      {lessons.length === 0 && <p className="retro-empty">No club trend is strong enough for a Lesson now.</p>}
      {GROUPS.map((group) => {
        const cards = active.filter((x) => x.factor * group.sign > 0).sort(mineFirst);
        return cards.length > 0 && <section key={group.title} aria-labelledby={`lessons-${group.title}`}>
          <h3 id={`lessons-${group.title}`}>{group.title}</h3><p className="metric-detail">{group.hint}</p>
          <ul className="lesson-grid">{cards.map(card)}</ul>
        </section>;
      })}
      {ignored.length > 0 && <details className="lesson-ignored"><summary>Ignored ({ignored.length})</summary><ul className="lesson-grid">{ignored.map(card)}</ul></details>}
      <div className={changed ? "lesson-toast" : undefined} role="status">{changed && <>
        <span id="lesson-change">{changed.enabled ? "Using" : "Ignoring"} “{headline(changed)}” from the next Run.</span>
        <button ref={undo} type="button" aria-describedby="lesson-change" disabled={busy === changed.id} onClick={() => void choose(changed, !changed.enabled, true)}>Undo</button>
      </>}</div>
    </div>}
  </CollapsibleSection>;
}
