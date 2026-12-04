import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { ChipPanel } from "../chips/ChipPanel";
import { ApproveScreen } from "./ApproveScreen";
import { FixturesSection } from "./FixturesSection";
import { TeamComparison } from "./TeamComparison";
import { PlanDiff } from "./PlanDiff";
import type { EditBody } from "./PlanEditActions";
import type { Plan, Review } from "./types";
import type { Player as SearchPlayer } from "../players/search";
import type { PlayersIndex } from "../preferences/types";
import type { Options } from "../preferences/types";
import { RunPanel } from "../preferences/RunPanel";
import { ImageWarmupStatus } from "../ui/ImageWarmupStatus";
import { CollapsibleSection } from "../ui/CollapsibleSection";
import "./review.css";

let cachedReview: Review | null = null;
let cachedPlayers: SearchPlayer[] = [];
let cachedPlayersSnapshotTime: string | null = null;
let cachedOptions: Options = { gameweek: null, positions: [] };
export function clearReviewMemoryCache() { cachedReview = null; cachedPlayers = []; cachedPlayersSnapshotTime = null; cachedOptions = { gameweek: null, positions: [] }; }

export function ReviewPage() {
  const [review, setReview] = useState<Review | null>(cachedReview);
  const [players, setPlayers] = useState<SearchPlayer[]>(cachedPlayers);
  const [playersSnapshotTime, setPlayersSnapshotTime] = useState<string | null>(cachedPlayersSnapshotTime);
  const [plan, setPlan] = useState<Plan | null>(cachedReview?.plan ?? null);
  const [error, setError] = useState<string | null>(null);
  const [staleReasons, setStaleReasons] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [undoAvailable, setUndoAvailable] = useState(false);
  const [approving, setApproving] = useState(false);
  const [options, setOptions] = useState<Options>(cachedOptions);
  const [latestRun, setLatestRun] = useState<{ approved?: boolean; status?: string } | null>(null);

  const load = useCallback(() => {
    if (cachedReview) {
      setReview(cachedReview);
      setPlan(cachedReview.plan);
      setError(null);
      api<{ stale: boolean; reasons: string[] }>("/review/revalidate", { method: "POST" })
        .then((result) => setStaleReasons(result.stale ? result.reasons : []))
        .catch(() => undefined);
    } else {
      setError(null);
      api<Review>("/review")
        .then((r) => {
          cachedReview = r;
          setReview(r);
          setPlan(r.plan);
          api<{ stale: boolean; reasons: string[] }>("/review/revalidate", { method: "POST" })
            .then((result) => setStaleReasons(result.stale ? result.reasons : []))
            .catch(() => undefined);
        })
        .catch((e: Error) => setError(e.message));
    }
    api<PlayersIndex>("/players").then((index) => { cachedPlayers = index.players; cachedPlayersSnapshotTime = index.snapshot_time; setPlayers(index.players); setPlayersSnapshotTime(index.snapshot_time); }).catch(() => setPlayers(cachedPlayers));
    api<Options>("/preferences/options").then((value) => { cachedOptions = value; setOptions(value); }).catch(() => undefined);
    api<{ approved?: boolean; status?: string }>("/runs/latest").then(setLatestRun).catch(() => setLatestRun(null));
  }, []);
  useEffect(load, [load]);
  useEffect(() => {
    if (!undoAvailable) return;
    const timer = window.setTimeout(() => setUndoAvailable(false), 5000);
    return () => window.clearTimeout(timer);
  }, [plan, undoAvailable]);

  async function edit(body: EditBody) {
    if (!plan) return;
    setBusy(true);
    setError(null);
    try {
      const updated = await api<Plan>(`/plans/${plan.id}/edit`, { method: "POST", body });
      setPlan(updated);
      if (cachedReview) cachedReview = { ...cachedReview, plan: updated };
      setUndoAvailable(!("reset" in body) && !("undo" in body));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (error && !review) {
    return (
      <p role="alert">
        Could not load the review: {error}{" "}
        <button type="button" className="button-quiet" onClick={load}>
          Retry
        </button>
      </p>
    );
  }
  if (!review || !plan) return <p role="status">Loading…</p>;

  if (approving) {
    return (
      <ApproveScreen
        plan={plan}
        chip={review.chips.recommended}
        dryRun={review.dry_run}
        transfersWriteVerified={review.transfers_write_verified}
        onApproved={() => { cachedReview = null; }}
        onUpdatedPlan={(updated) => {
          setPlan(updated);
          setApproving(false);
        }}
        onBack={() => setApproving(false)}
      />
    );
  }
  return (
    <div className="review">
      <header className="gw-header"><div><p className="eyebrow">THIS GAMEWEEK</p><h1>Gameweek {review.gameweek}</h1>
        {review.deadline && <p className="muted">Deadline {new Date(review.deadline).toLocaleString()}</p>}</div>
        <span className="run-status">Plan ready</span></header>
      <nav className="gw-steps" aria-label="Gameweek steps">
        <a href="/swipe">1 <span>Shortlist</span></a>
        <button type="button" className="button-quiet" aria-current="step">2 <span>Plan</span></button>
        <button type="button" className="button-quiet" onClick={() => setApproving(true)}>3 <span>Approve</span></button>
      </nav>
      <ImageWarmupStatus />
      <RunPanel pollMs={2000} playerLabel={(id) => players.find((p) => p.id === id)?.web_name ?? `player ${id}`} positions={options.positions} onRunStart={() => { cachedReview = null; }} onComplete={load} showExplanation={false} runButtonVariant="secondary" />
      {playersSnapshotTime && <p className="muted">Prices as of {new Date(playersSnapshotTime).toLocaleString()}</p>}
      {error && <p role="alert">{error}</p>}
      {staleReasons.length > 0 && <p className="warnings" role="status">The Snapshot changed while this Plan was open. Review it before approval. {staleReasons.join(" ")}</p>}
      <TeamComparison current={review.current_team} proposed={plan} players={players} busy={busy} onEdit={edit} />
      <FixturesSection grid={review.fixture_grid} players={players} />
      <PlanDiff plan={plan} players={players} busy={busy} chips={review.chips} onEdit={edit} />
      {undoAvailable && <div className="edit-toast" role="status"><span>Plan updated</span><button type="button" className="button-quiet" disabled={busy} onClick={() => edit({ undo: true })}>Undo</button></div>}
      {review.chips.warnings.length > 0 && <div role="alert" className="warnings"><ul>{review.chips.warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul></div>}
      <CollapsibleSection id="chip-advice" title="Chip status" defaultOpen={false}>
        <ChipPanel chips={review.chips} showWarnings={false} />
      </CollapsibleSection>
      {!latestRun?.approved && <a className="button-secondary back-shortlist" href="/swipe">Back to Shortlist</a>}
      <p>
        <button type="button" className="button-primary" onClick={() => setApproving(true)}>
          Approve
        </button>
      </p>
    </div>
  );
}
