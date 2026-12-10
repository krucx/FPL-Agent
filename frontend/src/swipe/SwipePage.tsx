import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { afterMutation, getQueryData, setQueryData, stillCurrent, useQuery } from "../data/query";
import { Avatar } from "../players/PlayerSearch";
import type { Player } from "../players/search";
import { clubAccents } from "../ui/clubs";
import { BusyButton } from "../ui/ActionProgress";
import "./swipe.css";

type Card = { player_id: number; name: string; team: string; position: number; price: number; form: number; xgi: number; availability: string; reason: string; category?: "transfer" | "bench"; label?: string; experts?: ExpertSource[]; photo_url?: string | null; badge_url?: string | null; fixtures: { opponent: string; difficulty: number; home: boolean }[] };
type ExpertSource = { expert: string; publisher: string; link: string; date: string };
type Run = { run_id: string; status: string; plan: unknown; approved?: boolean; apply_outcome?: { phase: string } | null; shortlist: Card[]; expert_notice?: string | null; swipes?: Swipe[] };
type Swipe = { player_id: number; kind: "accept" | "reject" | "skip" | "lock" | "start" | "no_preference" };
type Direction = Swipe["kind"];
type Point = { x: number; y: number };
const positions: Record<number, string> = { 1: "Goalkeeper", 2: "Defender", 3: "Midfielder", 4: "Forward" };
const stamp: Record<Direction, string> = { accept: "Accept", reject: "Reject", skip: "Skip", lock: "Lock", start: "Start", no_preference: "No preference" };
const playerFor = (card: Card, index: Player[]): Player => {
  const indexed = index.find((player) => player.id === card.player_id);
  return { id: card.player_id, web_name: card.name, full_name: card.name, club_name: card.team, club_code: card.team, position: positions[card.position] ?? "Player", price: card.price, availability: card.availability, photo_url: card.photo_url ?? indexed?.photo_url ?? null, badge_url: card.badge_url ?? indexed?.badge_url ?? null };
};

export const RUN_MOVED = "This Run changed since this page was shown, so it did not continue. The latest Swipes are shown: check them, then continue.";

const swipeKey = (swipes: Swipe[]) => swipes.map((swipe) => `${swipe.player_id}:${swipe.kind}`).sort().join(",");
const sameSwipes = (a: Swipe[], b: Swipe[]) => swipeKey(a) === swipeKey(b);

export function SwipePage({ onRunChange, onOpenPlan }: { onRunChange?: () => void; onOpenPlan?: () => void } = {}) {
  const [preparing, setPreparing] = useState(false);
  // The Shortlist is read through the shared data layer; while it is prepared, read it often.
  // After Refresh expert views the Run searches and curates again: read it often until it pauses.
  const [refreshing, setRefreshing] = useState(false);
  const runQuery = useQuery<Run>("/runs/latest", { poll: preparing || refreshing ? 1000 : undefined });
  const run = runQuery.data ?? null;
  const players = useQuery<{ players: Player[] }>("/players").data?.players ?? [];
  const [index, setIndex] = useState(0);
  const [swipes, setSwipes] = useState<Swipe[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  // Continue rebuilds the Plan: the Run's real progress shows in the Workflow progress card.
  const [continuing, setContinuing] = useState(false);
  const [drag, setDrag] = useState<{ delta: Point; reaction: Direction | null }>({ delta: { x: 0, y: 0 }, reaction: null });
  const [toast, setToast] = useState("");
  // Continuing with unreviewed cards is a bypass: the owner acknowledges it first.
  const [bypassing, setBypassing] = useState(false);
  const [acknowledged, setAcknowledged] = useState(false);
  const pointer = useRef<Point | null>(null);
  const saved = useRef<Swipe[]>([]);
  const undoFrame = useRef<{ index: number; swipes: Swipe[] } | null>(null);
  // The card position and the Swipes so far start from the server once per Run and Shortlist;
  // a quiet refresh of the same Run keeps the owner's place.
  const shownRun = useRef<string | null>(null);
  const showRun = useCallback((r: Run) => {
    shownRun.current = `${r.run_id}:${r.shortlist.length}`;
    const initial = r.swipes ?? []; setSwipes(initial); saved.current = initial;
    const done = new Set(initial.map(x => x.player_id));
    const next = r.shortlist.findIndex(x => !done.has(x.player_id));
    setIndex(r.status === "done" && r.plan && !r.approved ? 0 : next < 0 ? r.shortlist.length : next);
  }, []);
  useEffect(() => {
    if (run && shownRun.current !== `${run.run_id}:${run.shortlist.length}`) showRun(run);
  }, [run, showRun]);
  useEffect(() => {
    if (refreshing && run && run.status !== "running") { setRefreshing(false); showRun(run); void afterMutation("swipes"); onRunChange?.(); }
  }, [refreshing, run, showRun, onRunChange]);
  useEffect(() => setPreparing(Boolean(run && run.status === "running" && !run.plan && !run.shortlist?.length)), [run]);
  useEffect(() => { if (runQuery.error && !run) setError(runQuery.error.message); }, [runQuery.error, run]);
  const card = run?.shortlist?.[index];
  // A finished Plan reopens on changes; a stale one (an earlier input changed) waits for Continue.
  const planReady = run?.status === "done" && Boolean(run.plan);
  // Inside the Workflow, change stage without reloading the app.
  const openPlan = (event: React.MouseEvent) => { if (onOpenPlan) { event.preventDefault(); onOpenPlan(); } };

  const persist = async (next: Swipe[]) => {
    if (!run) return;
    setBusy(true); setError("");
    try {
      const updated = await api<Run>(`/runs/${run.run_id}/swipes`, { method: "PUT", body: { reactions: next } });
      saved.current = next; setSwipes(next); setQueryData("/runs/latest", updated);
      void afterMutation("swipes"); onRunChange?.();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };
  async function refreshExperts() {
    if (!run || busy || refreshing) return;
    setError(""); setRefreshing(true);
    try {
      setQueryData("/runs/latest", await api<Run>(`/runs/${run.run_id}/expert-views/refresh`, { method: "POST" }));
      onRunChange?.();
    } catch (e) { setError((e as Error).message); setRefreshing(false); }
  }
  const refreshButton = <div className="expert-refresh"><BusyButton className="button-quiet" busy={refreshing} busyLabel="Refreshing expert views…" disabled={busy} onClick={() => void refreshExperts()}>Refresh expert views</BusyButton><small className="muted">Searches the web again and rebuilds the cards. Reactions to players still shown are kept; the Plan needs Continue again.</small></div>;
  const unreviewed = run ? run.shortlist.filter(item => !swipes.some(x => x.player_id === item.player_id)).length : 0;
  async function decide(kind: Direction | "continue") {
    if (!run || busy) return;
    if (kind === "continue") { await continueRun(run); return; }
    if (!card) return;
    const actual = card.category === "bench" ? (kind === "accept" ? "start" : kind === "reject" ? "no_preference" : kind) : kind;
    const next = [...swipes.filter(x => x.player_id !== card.player_id), { player_id: card.player_id, kind: actual as Swipe["kind"] }];
    undoFrame.current = { index, swipes };
    await persist(next);
    setIndex(Math.min(index + 1, run.shortlist.length)); setDrag({ delta: { x: 0, y: 0 }, reaction: null });
    setToast(kind === "lock" ? "Locked until deadline, undo?" : `${stamp[actual as Direction]} saved, undo?`);
  }
  // Continue acts on the Swipes the owner saw: read the Run again first, and stop if it moved.
  async function continueRun(shown: Run) {
    setBusy(true); setContinuing(true); setError("");
    try {
      const current = await stillCurrent<Run>("/runs/latest", (fresh) => fresh.run_id === shown.run_id && fresh.status === shown.status
        && sameSwipes(fresh.swipes ?? [], saved.current));
      if (!current) {
        // Show the server's Swipes as they are now.
        const fresh = getQueryData<Run>("/runs/latest");
        if (fresh) showRun(fresh);
        setBypassing(false); setAcknowledged(false); setError(RUN_MOVED);
        return;
      }
      setQueryData("/runs/latest", await api<Run>(`/runs/${shown.run_id}/continue`, { method: "POST", body: { acknowledged: unreviewed > 0 && acknowledged } }));
      void afterMutation("continue");
      setBypassing(false); onRunChange?.();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); setContinuing(false); }
  }
  async function undo() {
    const frame = undoFrame.current;
    if (!frame || busy) return;
    await persist(frame.swipes); setIndex(frame.index); undoFrame.current = null;
    setToast("");
  }
  async function back() {
    if (busy) return;
    const previousIndex = Math.max(0, index - 1);
    if (previousIndex === index) return;
    setIndex(previousIndex); setToast("");
    // Re-send the whole checkpoint so the workflow resumes with the exact reviewed state.
    await persist(swipes);
  }
  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(""), 5000); return () => window.clearTimeout(timer);
  }, [toast]);
  useEffect(() => {
    function key(e: KeyboardEvent) {
      const target = e.target;
      if (target instanceof HTMLElement && target.matches("input, textarea, select, [contenteditable=true]")) return;
      if ((e.key.toLowerCase() === "z" || e.key === "Backspace") && index > 0) { e.preventDefault(); void back(); return; }
      if (!card) return;
      if (card.category === "bench" && e.key === "ArrowUp") { e.preventDefault(); return; }
      if (e.key === "ArrowRight") { e.preventDefault(); void decide("accept"); }
      if (e.key === "ArrowLeft") { e.preventDefault(); void decide("reject"); }
      if (e.key === "ArrowDown") { e.preventDefault(); void decide("skip"); }
      if (e.key === "ArrowUp") { e.preventDefault(); void decide("lock"); }
    }
    window.addEventListener("keydown", key); return () => window.removeEventListener("keydown", key);
  });
  function pointerDown(e: React.PointerEvent<HTMLElement>) { pointer.current = { x: e.clientX, y: e.clientY }; e.currentTarget.setPointerCapture(e.pointerId); }
  function pointerMove(e: React.PointerEvent<HTMLElement>) {
    if (!pointer.current) return;
    const delta = { x: e.clientX - pointer.current.x, y: e.clientY - pointer.current.y };
    const reaction: Direction | null = Math.max(Math.abs(delta.x), Math.abs(delta.y)) < 12 ? null : Math.abs(delta.x) > Math.abs(delta.y) ? (delta.x > 0 ? "accept" : "reject") : (delta.y < 0 ? "lock" : "skip");
    setDrag({ delta, reaction });
  }
  function pointerUp() { if (!pointer.current) return; const d = drag.delta; pointer.current = null; if (Math.max(Math.abs(d.x), Math.abs(d.y)) >= 90) { const kind = Math.abs(d.x) > Math.abs(d.y) ? (d.x > 0 ? "accept" : "reject") : (d.y < 0 ? "lock" : "skip"); if (!(card?.category === "bench" && kind === "lock")) void decide(kind); } setDrag({ delta: { x: 0, y: 0 }, reaction: null }); }

  if (error && !run) return <p role="alert">{error}</p>;
  if (!run) return <p role="status">Loading Shortlist…</p>;
  if (run.plan && run.apply_outcome?.phase === "before_write") return <section className="swipe"><h2>Shortlist locked</h2><p>Apply is unverified. Check FPL in Apply before changing reactions.</p><a className="button-quiet" href="/?stage=plan" onClick={openPlan}>Return to Plan</a></section>;
  if (!run.shortlist?.length) return <section className="swipe"><h2>Shortlist</h2><p>{run.status === "running" ? "Preparing the Shortlist…" : "This Run has no Shortlist. Start now in Data to prepare one."}</p></section>;
  const approvedNote = run.plan && run.approved ? <p className="warnings" role="note">This Plan is approved. Changing a reaction withdraws the Approval; approve and Apply the new Plan again.</p> : null;
  if (!card) return <section className="swipe"><h2>Review complete</h2>{approvedNote}{error && <p role="alert">{error}</p>}<div className="swipe-overview" aria-label="Shortlist overview">{run.shortlist.map((item, i) => { const current = swipes.find(x => x.player_id === item.player_id); return <button key={item.player_id} onClick={() => setIndex(i)}>{i + 1}<span>{current ? stamp[current.kind] : "Not reviewed"}</span></button>; })}</div>{refreshButton}{planReady ? <a className="button-quiet" href="/?stage=plan" onClick={openPlan}>Return to Plan</a> : <BusyButton className="button-primary" busy={continuing} busyLabel="Preparing the Plan…" disabled={busy} onClick={() => void decide("continue")}>Continue to Plan</BusyButton>}</section>;
  const reaction = swipes.find(x => x.player_id === card.player_id);
  const visibleStamp = drag.reaction ?? reaction?.kind ?? null;
  const accent = (clubAccents as Record<string, string>)[card.team] ?? "var(--border)";
  return <section className="swipe">
    <header className="swipe-heading"><div><p className="eyebrow">SHORTLIST REVIEW</p><h2>{card.category === "bench" ? "Should he start?" : "Shortlist"}</h2></div><button className="button-secondary" onClick={() => void back()} disabled={busy || index === 0}>Back</button></header>
    <p>Card {index + 1} of {run.shortlist.length} · {positions[card.position]}</p>
    {run.expert_notice && <p className="muted" role="note">{run.expert_notice}</p>}
    <nav className="swipe-overview" aria-label="Shortlist overview">{run.shortlist.map((item, i) => { const current = swipes.find(x => x.player_id === item.player_id); return <button key={item.player_id} aria-current={i === index ? "step" : undefined} onClick={() => setIndex(i)}>{i + 1}<span>{current ? stamp[current.kind] : "Not reviewed"}</span></button>; })}</nav>
    <article className={`swipe-card ${visibleStamp ? `reaction-${visibleStamp}` : ""}`} aria-label={`${card.name} ${card.category === "bench" ? "bench player" : "transfer target"}`} style={{ "--club-accent": accent, transform: `translate(${drag.delta.x}px, ${drag.delta.y}px) rotate(${drag.delta.x / 18}deg)` } as React.CSSProperties} onPointerDown={pointerDown} onPointerMove={pointerMove} onPointerUp={pointerUp} onPointerCancel={pointerUp}>
      {card.label && <span className="swipe-label">{card.label}</span>}
      {visibleStamp && <span className={`swipe-stamp stamp-${visibleStamp}`} aria-hidden="true">{stamp[visibleStamp]}</span>}
      <div className="swipe-player"><Avatar player={playerFor(card, players)} /><div><h3>{card.name}</h3><small>{card.team} · {positions[card.position]}</small></div><strong>£{card.price.toFixed(1)}m</strong></div>
      <p>Form {card.form} · xGI {card.xgi.toFixed(2)}</p><p>{card.availability}</p>
      {card.category !== "bench" && <div className="fixture-list"><strong>Next fixtures</strong>{card.fixtures.map((f, i) => <span className={`fixture difficulty-${f.difficulty}`} key={`${f.opponent}-${i}`}><b>{f.opponent}</b><small>{f.home ? "H" : "A"}</small><strong>{f.difficulty}</strong></span>)}{!card.fixtures.length && <span>No fixture</span>}</div>}
      <p>{card.reason}</p>
      <ExpertSources sources={card.experts} />
    </article>
    {reaction && <p className="current-reaction">Current reaction: <strong>{stamp[reaction.kind]}</strong></p>}
    <div className="swipe-actions">{card.category === "bench" ? <><button className="action-reject" onClick={() => void decide("reject")} disabled={busy}>No preference ←</button><button className="button-quiet" onClick={() => void decide("skip")} disabled={busy}>Skip ↓</button><button className="button-primary" onClick={() => void decide("accept")} disabled={busy}>Start him →</button></> : <><button className="action-reject" onClick={() => void decide("reject")} disabled={busy}>Reject ←</button><button className="button-quiet" onClick={() => void decide("skip")} disabled={busy}>Skip ↓</button><button className="action-lock" onClick={() => void decide("lock")} disabled={busy}>Super like ↑</button><button className="button-primary" onClick={() => void decide("accept")} disabled={busy}>Accept →</button></>}</div>
    {planReady ? <a className="button-quiet" href="/?stage=plan" onClick={openPlan}>Return to Plan</a> : bypassing ? <BypassSwipes unreviewed={unreviewed} acknowledged={acknowledged} busy={busy} continuing={continuing} onAcknowledge={setAcknowledged} onContinue={() => void decide("continue")} onCancel={() => { setBypassing(false); setAcknowledged(false); }} /> : <button className="button-secondary" disabled={busy} onClick={() => setBypassing(true)}>Continue with Swipes so far</button>}{refreshButton}{error && <p role="alert">{error}</p>}<p className="muted">Use arrow keys or swipe the card. Swipes save as you go.</p>
    {toast && <div className="swipe-toast" role="status"><span>{toast}</span><button onClick={() => void undo()} disabled={busy}>Undo</button></div>}
  </section>;
}

// Who backs the player, with links; "No expert input" when research failed or found nothing.
function ExpertSources({ sources }: { sources?: ExpertSource[] }) {
  if (!sources?.length) return <p className="expert-sources muted">No expert input</p>;
  return <p className="expert-sources"><strong>Expert views</strong>{sources.map((source) => <a key={source.link} href={source.link} target="_blank" rel="noopener noreferrer" title={`Published ${source.date}`}>{source.expert} · {source.publisher}</a>)}</p>;
}

// The acknowledgement for continuing to the Plan with Shortlist cards left unreviewed.
export function BypassSwipes({ unreviewed, acknowledged, busy, continuing = false, onAcknowledge, onContinue, onCancel }: { unreviewed: number; acknowledged: boolean; busy: boolean; continuing?: boolean; onAcknowledge: (value: boolean) => void; onContinue: () => void; onCancel: () => void }) {
  return <div className="warnings" role="group" aria-label="Continue without reviewing every card">
    <p>{unreviewed} {unreviewed === 1 ? "card is" : "cards are"} not reviewed.</p>
    <label className="flex min-h-11 items-center gap-2"><input type="checkbox" checked={acknowledged} onChange={(event) => onAcknowledge(event.target.checked)} />I understand the Plan uses the agent&apos;s Shortlist for unreviewed cards</label>
    <div className="flex flex-wrap gap-2"><BusyButton className="button-primary" busy={continuing} busyLabel="Preparing the Plan…" disabled={busy || !acknowledged} onClick={onContinue}>Continue to Plan</BusyButton><button className="button-quiet" disabled={busy} onClick={onCancel}>Keep reviewing</button></div>
  </div>;
}
