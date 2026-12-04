import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import "./swipe.css";

type Card = { player_id: number; name: string; team: string; position: number; price: number; form: number; xgi: number; availability: string; reason: string; category?: "transfer" | "bench"; fixtures: { opponent: string; difficulty: number; home: boolean }[] };
type Run = { run_id: string; status: string; plan: unknown; shortlist: Card[]; swipes?: Swipe[] };
type Swipe = { player_id: number; kind: "accept" | "reject" | "skip" | "lock" | "start" | "no_preference" };

const positions: Record<number, string> = { 1: "Goalkeeper", 2: "Defender", 3: "Midfielder", 4: "Forward" };

export function SwipePage() {
  const [run, setRun] = useState<Run | null>(null);
  const [index, setIndex] = useState(0);
  const [swipes, setSwipes] = useState<Swipe[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const pointer = useRef<{ x: number; y: number } | null>(null);
  const load = useCallback(() => api<Run>("/runs/latest").then(r => { setRun(r); setSwipes(r.swipes ?? []); setIndex((r.swipes ?? []).length); }).catch((e: Error) => setError(e.message)), []);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!run || run.status !== "running" || run.plan || run.shortlist?.length) return;
    const timer = window.setInterval(() => {
      void api<Run>(`/runs/${run.run_id}`).then(setRun).catch((e: Error) => setError(e.message));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [run]);
  const card = run?.shortlist?.[index];

  async function decide(kind: Swipe["kind"] | "continue") {
    if (!run || busy) return;
    const actual = card?.category === "bench"
      ? (kind === "accept" ? "start" : kind === "reject" ? "no_preference" : kind)
      : kind;
    const next = kind === "continue" ? swipes : [...swipes, { player_id: card!.player_id, kind: actual as Swipe["kind"] }];
    setBusy(true); setError("");
    try {
      if (kind === "continue") {
        setRun(await api<Run>(`/runs/${run.run_id}/continue`, { method: "POST" }));
      } else {
        setSwipes(next);
        setRun(await api<Run>(`/runs/${run.run_id}/swipes`, { method: "PUT", body: { reactions: next } }));
        setIndex(index + 1);
      }
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (card?.category === "bench" && e.key === "ArrowUp") {
        e.preventDefault();
        return;
      }
      if (e.key === "ArrowRight") { e.preventDefault(); void decide("accept"); }
      if (e.key === "ArrowLeft") { e.preventDefault(); void decide("reject"); }
      if (e.key === "ArrowDown") { e.preventDefault(); void decide("skip"); }
      if (e.key === "ArrowUp") { e.preventDefault(); void decide("lock"); }
    }
    window.addEventListener("keydown", key); return () => window.removeEventListener("keydown", key);
  });

  if (error && !run) return <p role="alert">{error}</p>;
  if (!run) return <p role="status">Loading Shortlist…</p>;
  if (run.plan) return <section className="swipe"><h1>Shortlist review complete</h1><p>Your Plan is ready.</p></section>;
  if (!run.shortlist?.length) return <section className="swipe"><h1>Shortlist</h1><p>{run.status === "running" ? "Preparing the Shortlist…" : "Start a Run to prepare the Shortlist."}</p>{run.status !== "running" && <button onClick={() => void api<{ run_id: string }>("/runs", { method: "POST" }).then(r => setRun({ run_id: r.run_id, status: "running", plan: null, shortlist: [] })).catch((e: Error) => setError(e.message))}>Start Run</button>}</section>;
  if (!card) return <section className="swipe"><h1>Review complete</h1>{error && <p role="alert">{error}</p>}<button disabled={busy} onClick={() => void decide("continue")}>Continue to Plan</button></section>;
  return <section className="swipe"><h1>{card.category === "bench" ? "Should he start?" : "Shortlist"}</h1><p>Card {index + 1} of {run.shortlist.length} · {positions[card.position]}</p><article className="swipe-card" aria-label={`${card.name} ${card.category === "bench" ? "bench player" : "transfer target"}`} onPointerDown={e => { pointer.current = { x: e.clientX, y: e.clientY }; }} onPointerUp={e => { if (!pointer.current) return; const dx = e.clientX - pointer.current.x; const dy = e.clientY - pointer.current.y; pointer.current = null; if (Math.max(Math.abs(dx), Math.abs(dy)) < 50) return; if (card.category === "bench" && dy < 0) return; void decide(Math.abs(dx) > Math.abs(dy) ? (dx > 0 ? "accept" : "reject") : (dy < 0 ? "lock" : "skip")); }}><h2>{card.name} <small>{card.team}</small></h2><p>£{card.price.toFixed(1)}m · Form {card.form} · xGI {card.xgi.toFixed(2)}</p><p>{card.availability}</p>{card.category !== "bench" && <p>Next fixtures: {card.fixtures.map(f => `${f.opponent} (${f.home ? "H" : "A"}, difficulty ${f.difficulty})`).join(" · ") || "No fixture"}</p>}<p>{card.reason}</p></article><div className="swipe-actions">{card.category === "bench" ? <><button onClick={() => void decide("reject")} disabled={busy}>No preference ←</button><button onClick={() => void decide("skip")} disabled={busy}>Skip ↓</button><button className="primary" onClick={() => void decide("accept")} disabled={busy}>Start him →</button></> : <><button onClick={() => void decide("reject")} disabled={busy}>Reject ←</button><button onClick={() => void decide("skip")} disabled={busy}>Skip ↓</button><button onClick={() => void decide("lock")} disabled={busy}>Super like ↑</button><button className="primary" onClick={() => void decide("accept")} disabled={busy}>Accept →</button></>}</div><button disabled={busy} onClick={() => void decide("continue")}>Continue with Swipes so far</button>{error && <p role="alert">{error}</p>}<p className="muted">Use arrow keys or swipe the card. Swipes save as you go.</p></section>;
}
