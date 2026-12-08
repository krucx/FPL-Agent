import { useCallback, useEffect, useState } from "react";
import { ApiError, api } from "../api";
import { ChipPanel } from "../chips/ChipPanel";
import { ApproveScreen } from "./ApproveScreen";
import { FixturesSection } from "./FixturesSection";
import { TeamComparison } from "./TeamComparison";
import { PlanDiff } from "./PlanDiff";
import type { EditBody } from "./PlanEditActions";
import type { ApplyState, Plan, Review } from "./types";
import type { Player as SearchPlayer } from "../players/search";
import type { PlayersIndex, Run } from "../preferences/types";
import type { Options } from "../preferences/types";
import { RunPanel } from "../preferences/RunPanel";
import { CollapsibleSection } from "../ui/CollapsibleSection";
import "./review.css";

// How long to wait before asking again while FPL has not opened the next Gameweek.
export const PAST_DEADLINE_RETRY_MS = 30_000;

// Past a Deadline the review answers with one of these instead of a failure.
type PastDeadline = { code: "snapshot_expired" | "gameweek_not_open"; gameweek: number | null; gameweek_in_play?: number | null; message: string };

function pastDeadline(e: unknown): PastDeadline | null {
  if (!(e instanceof ApiError)) return null;
  const detail = e.detail as Partial<PastDeadline> | null;
  return detail && (detail.code === "snapshot_expired" || detail.code === "gameweek_not_open") ? (detail as PastDeadline) : null;
}

let cachedReview: Review | null = null;
let cachedPlayers: SearchPlayer[] = [];
let cachedPlayersSnapshotTime: string | null = null;
let cachedOptions: Options = { gameweek: null, positions: [] };
export function clearReviewMemoryCache() { cachedReview = null; cachedPlayers = []; cachedPlayersSnapshotTime = null; cachedOptions = { gameweek: null, positions: [] }; }

export type PlanView = "plan" | "approval";

// The Plan and Approval stages. The Workflow owns which one shows; on its own it keeps track itself.
export function ReviewPage({ view, onView, onApproved, onEdited }: { view?: PlanView; onView?: (view: PlanView) => void; onApproved?: (apply: ApplyState) => void; onEdited?: () => void } = {}) {
  const [review, setReview] = useState<Review | null>(cachedReview);
  const [players, setPlayers] = useState<SearchPlayer[]>(cachedPlayers);
  const [playersSnapshotTime, setPlayersSnapshotTime] = useState<string | null>(cachedPlayersSnapshotTime);
  const [plan, setPlan] = useState<Plan | null>(cachedReview?.plan ?? null);
  const [error, setError] = useState<string | null>(null);
  const [waiting, setWaiting] = useState<PastDeadline | null>(null);
  const [staleReasons, setStaleReasons] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [undoAvailable, setUndoAvailable] = useState(false);
  const [ownView, setOwnView] = useState<PlanView>("plan");
  const [approvedHere, setApprovedHere] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const showing = view ?? ownView;
  const show = onView ?? setOwnView;
  const [options, setOptions] = useState<Options>(cachedOptions);
  const [latestRun, setLatestRun] = useState<Run | null>(null);
  const [latestRunState, setLatestRunState] = useState<"checking" | "missing" | "available" | "unavailable">("checking");

  const load = useCallback(() => {
    if (cachedReview) {
      setReview(cachedReview);
      setPlan(cachedReview.plan);
      setError(null);
      api<{ stale: boolean; reasons: string[] }>("/review/revalidate", { method: "POST" })
        .then((result) => setStaleReasons(result.stale ? result.reasons : []))
        .catch((e: Error) => {
          // The open Plan's Gameweek is locked now: drop it and refresh for the next one.
          const past = pastDeadline(e);
          if (!past) return;
          cachedReview = null;
          setReview(null);
          setPlan(null);
          setWaiting(past);
        });
    } else {
      setError(null);
      api<Review>("/review")
        .then((r) => {
          setWaiting(null);
          cachedReview = r;
          setReview(r);
          setPlan(r.plan);
          api<{ stale: boolean; reasons: string[] }>("/review/revalidate", { method: "POST" })
            .then((result) => setStaleReasons(result.stale ? result.reasons : []))
            .catch(() => undefined);
        })
        .catch((e: Error) => {
          const past = pastDeadline(e);
          if (past) setWaiting(past);
          else setError(e.message);
        });
    }
    api<PlayersIndex>("/players").then((index) => { cachedPlayers = index.players; cachedPlayersSnapshotTime = index.snapshot_time; setPlayers(index.players); setPlayersSnapshotTime(index.snapshot_time); }).catch(() => setPlayers(cachedPlayers));
    api<Options>("/preferences/options").then((value) => { cachedOptions = value; setOptions(value); }).catch(() => undefined);
    setLatestRunState("checking");
    api<Run>("/runs/latest")
      .then((run) => {
        setLatestRun(run);
        setLatestRunState("available");
      })
      .catch((e: Error) => {
        setLatestRun(null);
        setLatestRunState(e instanceof ApiError && e.status === 404 ? "missing" : "unavailable");
      });
  }, []);
  useEffect(load, [load]);
  // A check adopted newer FPL data: read the review again, keeping the screen as it is.
  const refresh = useCallback(() => {
    api<Review>("/review")
      .then((r) => { cachedReview = r; setReview(r); setPlan((shown) => (shown?.id === r.plan.id ? r.plan : shown)); })
      .catch(() => { cachedReview = null; });
  }, []);
  useEffect(() => {
    if (waiting?.code !== "gameweek_not_open") return;
    const timer = window.setTimeout(load, PAST_DEADLINE_RETRY_MS);
    return () => window.clearTimeout(timer);
  }, [waiting, load]);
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
      if (updated.id !== plan.id && latestRun?.approved) {
        // A different revision withdraws the Approval; the Run summary says so once re-read.
        setLatestRun({ ...latestRun, approved: false, apply_outcome: null });
        setNotice("The Plan changed, so its Approval was withdrawn. Approve it again before Apply.");
      }
      setPlan(updated);
      onEdited?.();
      if (cachedReview) cachedReview = { ...cachedReview, plan: updated };
      setUndoAvailable(!("reset" in body) && !("undo" in body));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (waiting && !review) {
    return (
      <div className="review">
        <header className="gw-header"><div><p className="eyebrow">NEXT GAMEWEEK</p><h2>{waiting.gameweek ? `Gameweek ${waiting.gameweek}` : "Next Gameweek"}</h2>
          <p className="gw-lock-note" role="status">{waiting.message}</p></div></header>
        {waiting.code === "snapshot_expired" && (
          <RunPanel pollMs={2000} playerLabel={(id) => players.find((p) => p.id === id)?.web_name ?? `player ${id}`} positions={options.positions} onRunStart={() => { cachedReview = null; }} onComplete={load} showExplanation={false} runButtonVariant="secondary" autoStartGameweek={waiting.gameweek} />
        )}
      </div>
    );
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

  const runProducedPlan = latestRunState === "available" && latestRun?.status === "done" && latestRun.gameweek === review.gameweek;
  const runStatus = runProducedPlan
    ? `Plan produced by Run · ${formatRunTime(latestRun.started_at)}`
    : latestRunState === "checking"
      ? "Checking Run status…"
      : latestRunState === "missing"
        ? "Provisional Plan · no Run yet"
        : latestRunState === "unavailable"
          ? "Provisional Plan · Run status unavailable"
          : latestRun?.gameweek && latestRun.gameweek !== review.gameweek
            ? `Provisional Plan · latest Run was for GW${latestRun.gameweek}`
            : latestRun?.status === "running"
              ? "Provisional Plan · Run in progress"
              : latestRun?.status === "failed"
                ? "Provisional Plan · latest Run failed"
                : "Provisional Plan · complete a Run first";
  const fplBlocksApproval = review.approval?.allowed === false;
  const approvalDisabled = !runProducedPlan || fplBlocksApproval;
  const lockedGameweek = review.gameweek_in_play != null && review.gameweek_in_play !== review.gameweek ? review.gameweek_in_play : null;
  const approvalReason = fplBlocksApproval
    ? review.approval?.reason ?? "FPL does not accept changes for this Gameweek yet."
    : latestRunState === "checking"
    ? "Checking whether a Run produced this Plan."
    : latestRunState === "unavailable"
      ? "Run status is unavailable. Refresh before approving this Plan."
      : "Run the recommendation before approving this Plan.";

  if (approvedHere) return <div className="panel"><h2>Approved</h2><p>Nothing has been changed on FPL. Apply asks for its own confirmation.</p><a className="button-primary inline-block" href="/?stage=apply">Go to Apply</a></div>;
  if (showing === "approval") {
    if (approvalDisabled) {
      return <div className="panel"><h2>Approval</h2><p>{approvalReason}</p><button type="button" className="button-secondary" onClick={() => show("plan")}>Back to Plan</button></div>;
    }
    return (
      <ApproveScreen
        plan={plan}
        chip={review.chips.advice.find((advice) => advice.name === plan.chip) ?? null}
        dryRun={review.dry_run}
        transfersWriteVerified={review.transfers_write_verified}
        onApproved={(result) => { if (onApproved) onApproved(result); else setApprovedHere(true); }}
        onRefreshed={refresh}
        onUpdatedPlan={(updated) => {
          setPlan(updated);
          if (cachedReview) cachedReview = { ...cachedReview, plan: updated };
          show("plan");
        }}
        onChipDeclined={(updated) => {
          setPlan(updated);
          if (cachedReview) cachedReview = { ...cachedReview, plan: updated };
          onEdited?.();
          setNotice("Chip declined. The Plan was recalculated without it: review it, then approve.");
          show("plan");
        }}
        onBack={() => show("plan")}
      />
    );
  }
  return (
    <div className="review">
      <header className="gw-header"><div><p className="eyebrow">{lockedGameweek ? "NEXT GAMEWEEK" : "THIS GAMEWEEK"}</p><h2>Plan</h2>
        {review.deadline && <p className="muted">Deadline {new Date(review.deadline).toLocaleString()}</p>}
        {lockedGameweek && <>
          <p className="gw-lock-note">Gameweek {lockedGameweek} is in play and locked. This Plan is for Gameweek {review.gameweek}.</p>
          <p className="muted">Projections use the statistics FPL has published so far; Gameweek {lockedGameweek} is not finished, so its results are not final.</p>
        </>}</div>
        <span className="run-status">{runStatus}</span></header>
      {playersSnapshotTime && <p className="muted">Prices as of {new Date(playersSnapshotTime).toLocaleString()}</p>}
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status" className="warnings">{notice}</p>}
      {latestRun?.approved && latestRun.gameweek === review.gameweek && <p role="note" className="muted">This Plan is approved. Editing it withdraws the Approval; approve it and Apply again. A team already applied on FPL is not changed until you Apply again.</p>}
      {staleReasons.length > 0 && <p className="warnings" role="status">The Snapshot changed while this Plan was open. Review it before approval. {staleReasons.join(" ")}</p>}
      <TeamComparison current={review.current_team} proposed={plan} players={players} busy={busy} onEdit={edit} />
      <FixturesSection grid={review.fixture_grid} players={players} />
      <PlanDiff plan={plan} players={players} busy={busy} chips={review.chips} onEdit={edit} />
      {runProducedPlan && latestRun.explanation && explainsPlan(latestRun.plan, plan) && <CollapsibleSection id="plan-explanation" title={latestRun.explanation.source === "llm" ? "Why this Plan" : "Plan summary"} regionLabel="Plan explanation">
        <p>{latestRun.explanation.summary}</p>
        {latestRun.explanation.risks.length > 0 && <><h3 className="font-semibold">Risks</h3><ul>{latestRun.explanation.risks.map((risk) => <li key={risk}>{risk}</li>)}</ul></>}
      </CollapsibleSection>}
      {undoAvailable && <div className="edit-toast" role="status"><span>Plan updated</span><button type="button" className="button-quiet" disabled={busy} onClick={() => edit({ undo: true })}>Undo</button></div>}
      {review.chips.warnings.length > 0 && <div role="alert" className="warnings"><ul>{review.chips.warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul></div>}
      <CollapsibleSection id="chip-advice" title="Chip status" defaultOpen={false}>
        <ChipPanel chips={review.chips} showWarnings={false} />
      </CollapsibleSection>
      {!latestRun?.approved && <a className="button-secondary back-shortlist" href="/?stage=swipes">Back to Shortlist</a>}
      {approvalDisabled && <p id="approval-run-reason" className="muted">{approvalReason}</p>}
      <p>
        <button type="button" className="button-primary" onClick={() => show("approval")} disabled={approvalDisabled} aria-describedby={approvalDisabled ? "approval-run-reason" : undefined}>
          Approve
        </button>
      </p>
    </div>
  );
}

// The Run's explanation is about the Plan the Run produced. Show it only for that Plan: the
// review recomputes its own, which can differ (a Chip, a later edit).
function explainsPlan(runPlan: Record<string, unknown> | null, plan: Plan): boolean {
  const produced = runPlan as { transfers?: { out_id: number; in_id: number }[]; captain?: number; chip?: string | null } | null;
  if (!produced?.transfers || plan.edited_by_owner) return false;
  const key = (pairs: [number, number][]) => pairs.map(([out, into]) => `${out}>${into}`).sort().join(",");
  return key(produced.transfers.map((t) => [t.out_id, t.in_id])) === key(plan.transfers.map((t) => [t.out.id, t.in.id]))
    && produced.captain === plan.captain.id && (produced.chip ?? null) === plan.chip;
}

function formatRunTime(value: string): string {
  return new Date(value).toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" });
}
