import { useEffect, useState } from "react";
import { api } from "../api";
import { useNavigate, useSearchParams } from "react-router-dom";
import { ChecklistView } from "../review/ChecklistView";
import { clearReviewMemoryCache, ReviewPage } from "../review/ReviewPage";
import type { Checklist } from "../review/types";
import { SwipePage } from "../swipe/SwipePage";
import { RetrospectivePage } from "../retro/RetrospectivePage";
import { RunHistory } from "../history/RunHistory";
import type { Run } from "../preferences/types";
import { DataStage } from "./DataStage";
import { SavedPlan } from "./SavedPlan";
import { StageMap } from "./StageMap";
import { StrategyStage } from "./StrategyStage";
import { currentStage, currentWeekStages, pastWeekStages, runFor, type StageId } from "./stages";
import { clearWorkflowCache, useWorkflow, type RunRecord } from "./useWorkflow";

// The checklist comes back once, with Approval. Kept while the app is open.
let savedChecklist: { runId: string | undefined; checklist: Checklist } | null = null;
export function clearWorkflowMemory() { savedChecklist = null; clearWorkflowCache(); }

// One Gameweek: a persistent stage map and one stage's content at a time.
export function WorkflowPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const requestedStage = params.get("stage") as StageId | null;
  const { options, latest, runs, reviewed, finished, refresh, ready } = useWorkflow(requestedStage ?? "");
  const current = options.gameweek ?? latest?.gameweek ?? null;
  const requestedWeek = Number(params.get("gw")) || null;
  const past = requestedWeek !== null && current !== null && requestedWeek < current;
  const gameweek = past ? requestedWeek : current;

  const href = (stage: StageId, week: number | null = past ? gameweek : null) => `/?${week === null ? "" : `gw=${week}&`}stage=${stage}`;
  const go = (stage: StageId) => navigate(href(stage));

  const run = runFor(latest, current);
  const weekRuns = past ? (runs ?? []).filter((item) => item.gameweek === gameweek) : [];
  // The Plan to show for a past week: the approved one, otherwise the newest.
  const savedRun = weekRuns.find((item) => item.approved && item.plan) ?? weekRuns.find((item) => item.plan);
  const stages = past
    ? pastWeekStages({ runs: weekRuns.length > 0, plan: Boolean(savedRun), retrospective: reviewed.includes(gameweek!) })
    : currentWeekStages(run);
  const fallback = past ? "plan" : currentStage(run);
  const selected = stages.some((stage) => stage.id === requestedStage) ? requestedStage! : fallback;

  // Pin the opening stage in the address, so a finishing Run does not swap the content away.
  useEffect(() => {
    if (ready && requestedStage !== selected) navigate(href(selected), { replace: true });
  }, [ready, requestedStage, selected]);

  const weeks = current === null ? [] : Array.from({ length: current }, (_, index) => current - index);
  return <div className="workflow">
    <header className="flex flex-wrap items-end justify-between gap-3">
      <div><p className="eyebrow">{past ? "PAST GAMEWEEK" : "GAMEWEEK WORKFLOW"}</p><h1>{gameweek === null ? "This Gameweek" : `Gameweek ${gameweek}`}</h1></div>
      {weeks.length > 0 && <label className="flex items-center gap-2 text-sm font-semibold">Gameweek
        <select className="min-h-11" value={gameweek ?? ""} onChange={(event) => { const week = Number(event.target.value); navigate(week === current ? "/" : `/?gw=${week}`); }}>
          {weeks.map((week) => <option key={week} value={week}>{week === current ? `GW ${week} (current)` : `GW ${week}`}</option>)}
        </select>
      </label>}
    </header>
    {!ready ? <p role="status">Loading…</p> : <>
      <StageMap stages={stages} selected={selected} href={(stage) => href(stage)} />
      <section aria-label={`${stages.find((stage) => stage.id === selected)!.label} stage`}>
        {past
          ? <PastStage stage={selected} gameweek={gameweek!} savedRun={savedRun} loading={runs === null} />
          : <CurrentStage stage={selected} gameweek={current} run={run} positions={options.positions} finished={finished} go={go} refresh={refresh} />}
      </section>
    </>}
  </div>;
}

function PastStage({ stage, gameweek, savedRun, loading }: { stage: StageId; gameweek: number; savedRun: RunRecord | undefined; loading: boolean }) {
  if (stage === "runs") return <RunHistory key={gameweek} gameweek={gameweek} />;
  if (stage === "retrospective") return <RetrospectivePage key={gameweek} gameweek={gameweek} runnable />;
  if (loading) return <p role="status">Loading saved Plan…</p>;
  if (!savedRun?.plan) return <p className="panel">No Plan was saved for Gameweek {gameweek}.</p>;
  return <SavedPlan plan={savedRun.plan} startedAt={savedRun.started_at} approved={Boolean(savedRun.approved)} />;
}

function CurrentStage({ stage, gameweek, run, positions, finished, go, refresh }: {
  stage: StageId; gameweek: number | null; run: Run | null;
  positions: Parameters<typeof DataStage>[0]["positions"]; finished: number;
  go: (stage: StageId) => void; refresh: () => void;
}) {
  if (stage === "data") return <DataStage gameweek={gameweek} run={run} positions={positions} onStarted={() => { clearReviewMemoryCache(); savedChecklist = null; refresh(); }} onChanged={() => { clearReviewMemoryCache(); refresh(); }} />;
  if (stage === "strategy") return <StrategyStage run={run} onChanged={() => { clearReviewMemoryCache(); refresh(); }} />;
  if (stage === "swipes") {
    if (!run) return <Locked message="Start a Run in Data first. It prepares the Shortlist." action="Go to Data" onAction={() => go("data")} />;
    if (run.stages?.strategy === "waiting") return <BypassStrategy run={run} onChanged={() => { clearReviewMemoryCache(); refresh(); }} go={go} />;
    const swipes = run.stages?.swipes;
    if (run.status === "running" && (swipes === "pending" || swipes === "running" || swipes === "stale")) return <p className="panel" role="status">Preparing the Shortlist…</p>;
    return <SwipePage onRunChange={refresh} onOpenPlan={() => go("plan")} />;
  }
  // Data and the Plan cannot be bypassed: the Plan opens once this Run has generated it.
  if (stage === "plan" && !(run?.status === "done" && (!run.stages || run.stages.plan === "done"))) return <PlanNotReady run={run} go={go} />;
  if (stage === "plan" || stage === "approval") {
    return <ReviewPage key={finished} view={stage} onView={(view) => go(view)} onEdited={() => { savedChecklist = null; }} onApproved={(checklist) => {
      savedChecklist = { runId: run?.run_id, checklist };
      go("apply");
      refresh();
    }} />;
  }
  if (stage === "apply") {
    // A newer Run replaces the Plan that was approved, and its checklist with it.
    if (savedChecklist && savedChecklist.runId === run?.run_id) return <ChecklistView checklist={savedChecklist.checklist} />;
    if (!run?.approved) return <Locked message="Approve the Plan before Apply." action="Go to Plan" onAction={() => go("plan")} />;
    return <div className="panel"><h2>Apply</h2><p>This Gameweek&apos;s Plan is approved. The checklist is shown right after Approval. Check your team on FPL.</p>
      <a className="button-secondary" href="https://fantasy.premierleague.com/transfers" target="_blank" rel="noreferrer">Open the FPL transfers page</a></div>;
  }
  return <>
    <p className="panel">This Gameweek&apos;s Retrospective follows once FPL has final results.</p>
    <RetrospectivePage gameweek={gameweek} />
  </>;
}

function PlanNotReady({ run, go }: { run: Run | null; go: (stage: StageId) => void }) {
  if (!run) return <Locked message="Start now in Data first. The Plan is generated after Swipes." action="Go to Data" onAction={() => go("data")} />;
  if (run.status === "failed") return <Locked message={`The Run failed${run.failure ? `: ${run.failure.message}` : "."} Retry it in Data.`} action="Go to Data" onAction={() => go("data")} />;
  if (run.stages?.plan === "stale") return <Locked message="This Plan is stale: an earlier input changed after it was generated. It is generated again after you review Swipes or continue." action="Go to Swipes" onAction={() => go("swipes")} />;
  if (run.stages?.plan === "running") return <p className="panel" role="status">Preparing the Plan…</p>;
  const next = currentStage(run);
  return <Locked message="The Plan is generated after Swipes or an acknowledged Continue." action={`Go to ${next === "strategy" ? "Strategy" : next === "data" ? "Data" : "Swipes"}`} onAction={() => go(next)} />;
}

// Moving past an unreviewed Strategy needs the owner's acknowledgement; the saved Strategy applies.
function BypassStrategy({ run, onChanged, go }: { run: Run; onChanged: () => void; go: (stage: StageId) => void }) {
  const [acknowledged, setAcknowledged] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function bypass() {
    setBusy(true); setError("");
    try { await api(`/runs/${run.run_id}/strategy`, { method: "POST", body: { bypass: true } }); onChanged(); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  return <div className="panel">
    <h2>Swipes</h2>
    <p>Strategy review is waiting. The Shortlist is prepared after it.</p>
    <button type="button" className="button-secondary" onClick={() => go("strategy")}>Review Strategy</button>
    <div className="warnings mt-4" role="group" aria-label="Continue without Strategy review">
      <label className="flex min-h-11 items-center gap-2"><input type="checkbox" checked={acknowledged} onChange={(event) => setAcknowledged(event.target.checked)} />I understand this Run uses the {run.strategy_override ? "Gameweek's" : "saved"} Strategy without review</label>
      <button type="button" className="button-primary" disabled={busy || !acknowledged} onClick={() => void bypass()}>Continue without Strategy review</button>
    </div>
    {error && <p role="alert" className="error">{error}</p>}
  </div>;
}

function Locked({ message, action, onAction }: { message: string; action: string; onAction: () => void }) {
  return <div className="panel"><p>{message}</p><button type="button" className="button-secondary" onClick={onAction}>{action}</button></div>;
}
