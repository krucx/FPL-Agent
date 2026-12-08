import { useEffect, useState } from "react";
import { api } from "../api";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { clearReviewMemoryCache, ReviewPage } from "../review/ReviewPage";
import { SwipePage } from "../swipe/SwipePage";
import { RetrospectivePage } from "../retro/RetrospectivePage";
import { RunHistory } from "../history/RunHistory";
import type { Run } from "../preferences/types";
import { ApplyStage } from "./ApplyStage";
import { DataStage } from "./DataStage";
import { PriorRetrospectiveStage } from "./PriorRetrospectiveStage";
import { SavedPlan } from "./SavedPlan";
import { StageMap } from "./StageMap";
import { StrategyStage } from "./StrategyStage";
import { WorkflowProgress } from "./WorkflowProgress";
import { currentStage, currentWeekStages, LABELS, pastWeekStages, runFor, type RetroState, type StageId } from "./stages";
import { clearWorkflowCache, useWorkflow, type RunRecord } from "./useWorkflow";

export function clearWorkflowMemory() { clearWorkflowCache(); }

// One Gameweek: a persistent stage map and one stage's content at a time.
export function WorkflowPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const requestedStage = params.get("stage") as StageId | null;
  const requestedRun = params.get("run");
  const { options, latest, runs, retrospectives, refreshRetrospectives, finished, refresh, ready } = useWorkflow(params.toString());
  const current = options.gameweek ?? latest?.gameweek ?? null;
  const requestedWeek = Number(params.get("gw")) || null;
  const past = requestedWeek !== null && (current === null || requestedWeek < current);
  const savedRunView = requestedRun !== null && requestedRun !== latest?.run_id;
  const archived = past || savedRunView;
  const gameweek = archived ? requestedWeek : current;

  const href = (stage: StageId) => {
    const next = new URLSearchParams();
    if (archived && requestedWeek !== null) next.set("gw", String(requestedWeek));
    next.set("stage", stage);
    if (archived && requestedRun !== null) next.set("run", requestedRun);
    return `/?${next}`;
  };
  const go = (stage: StageId) => navigate(href(stage));

  const run = runFor(latest, current);
  const weekRuns = archived ? (runs ?? []).filter((item) => item.gameweek === gameweek) : [];
  // A notification can name a specific Run. The Gameweek selector uses the approved Plan or the newest.
  const savedRun = requestedRun !== null
    ? weekRuns.find((item) => item.run_id === requestedRun && item.plan)
    : weekRuns.find((item) => item.approved && item.plan) ?? weekRuns.find((item) => item.plan);
  const stages = archived
    ? pastWeekStages({ runs: weekRuns.length > 0, plan: Boolean(savedRun), retrospective: gameweek === null ? undefined : retrospectives[gameweek] })
    : currentWeekStages(run, current === null ? undefined : retrospectives[current]);
  // Data is the recovery stage for the current Run. Superseded Runs can be inspected in history.
  const fallback = archived ? (requestedRun !== null && requestedStage === "data" ? "runs" : "plan") : currentStage(run);
  const selected = stages.some((stage) => stage.id === requestedStage) ? requestedStage! : fallback;

  // Pin the opening stage in the address, so a finishing Run does not swap the content away.
  // A link to the current Run drops its Run id, so a newer Run does not turn it into a saved view.
  const followedCurrent = requestedRun !== null && !archived;
  useEffect(() => {
    if (ready && (requestedStage !== selected || followedCurrent)) navigate(href(selected), { replace: true });
  }, [ready, requestedStage, selected, followedCurrent]);

  const weeks = current === null ? [] : Array.from({ length: current }, (_, index) => current - index);
  return <div className="workflow">
    <header className="flex flex-wrap items-end justify-between gap-3">
      <div><p className="eyebrow">{past ? "PAST GAMEWEEK" : savedRunView ? "SAVED RUN" : "GAMEWEEK WORKFLOW"}</p><h1>{gameweek === null ? "This Gameweek" : `Gameweek ${gameweek}`}</h1>
        {savedRunView && !past && <Link className="inline-flex min-h-11 items-center" to="/">Back to the current Run</Link>}
      </div>
      {weeks.length > 0 && <label className="flex items-center gap-2 text-sm font-semibold">Gameweek
        <select className="min-h-11" value={gameweek ?? ""} onChange={(event) => { const week = Number(event.target.value); navigate(week === current ? "/" : `/?gw=${week}`); }}>
          {weeks.map((week) => <option key={week} value={week}>{`GW ${week}${week === current ? " (current)" : ""}${retrospectives[week] === "review" ? " · to review" : ""}`}</option>)}
        </select>
      </label>}
    </header>
    {ready && <StageMap stages={stages} selected={selected} href={(stage) => href(stage)} />}
    <WorkflowProgress gameweek={gameweek} onRunChange={refresh} />
    {!ready ? <p role="status">Loading…</p> :
      <section className="workflow-stage-content" aria-label={`${stages.find((stage) => stage.id === selected)!.label} stage`}>
        {archived
          ? <PastStage stage={selected} gameweek={gameweek} runId={requestedRun} savedRun={savedRun} loading={runs === null} onReviewChanged={refreshRetrospectives} />
          : <CurrentStage stage={selected} gameweek={current} run={run} retrospectives={retrospectives} positions={options.positions} finished={finished} go={go} refresh={refresh} onReviewChanged={refreshRetrospectives} />}
      </section>
    }
  </div>;
}

function PastStage({ stage, gameweek, runId, savedRun, loading, onReviewChanged }: { stage: StageId; gameweek: number | null; runId: string | null; savedRun: RunRecord | undefined; loading: boolean; onReviewChanged: () => void }) {
  if (stage === "runs") return <RunHistory key={runId ?? gameweek} gameweek={gameweek} runId={runId} />;
  if (stage === "retrospective") return <RetrospectivePage key={gameweek} gameweek={gameweek} onChanged={onReviewChanged} />;
  if (loading) return <p role="status">Loading saved Plan…</p>;
  if (!savedRun?.plan) return <p className="panel">No Plan was saved for Gameweek {gameweek}.</p>;
  return <SavedPlan plan={savedRun.plan} startedAt={savedRun.started_at} approved={Boolean(savedRun.approved)} />;
}

function CurrentStage({ stage, gameweek, run, retrospectives, positions, finished, go, refresh, onReviewChanged }: {
  stage: StageId; gameweek: number | null; run: Run | null; retrospectives: Record<number, RetroState>;
  positions: Parameters<typeof DataStage>[0]["positions"]; finished: number;
  go: (stage: StageId) => void; refresh: () => void; onReviewChanged: () => void;
}) {
  if (stage === "data") return <DataStage gameweek={gameweek} run={run} positions={positions} onStarted={() => { clearReviewMemoryCache(); refresh(); }} onChanged={() => { clearReviewMemoryCache(); refresh(); }} />;
  if (stage === "prior_retrospective" && run?.prior_retrospective_gameweek) {
    return <PriorRetrospectiveStage key={run.run_id} run={run} reviewed={retrospectives[run.prior_retrospective_gameweek] === "done"} onReviewChanged={onReviewChanged}
      onContinued={() => { clearReviewMemoryCache(); go("strategy"); refresh(); }} />;
  }
  if ((stage === "strategy" || stage === "swipes") && run?.stages?.prior_retrospective === "waiting") {
    return <Locked message={`Review Gameweek ${run.prior_retrospective_gameweek}'s Retrospective first, or acknowledge continuing without it.`} action="Go to Prior Retrospective" onAction={() => go("prior_retrospective")} />;
  }
  if (stage === "swipes" && run?.stages?.data === "waiting") {
    return <Locked message="Sign in to FPL and press Continue in Data first. It prepares the Shortlist." action="Go to Data" onAction={() => go("data")} />;
  }
  if (stage === "strategy") return <StrategyStage run={run} onChanged={() => { clearReviewMemoryCache(); refresh(); }} />;
  if (stage === "swipes") {
    if (!run) return <Locked message="Start a Run in Data first. It prepares the Shortlist." action="Go to Data" onAction={() => go("data")} />;
    if (run.stages?.strategy === "waiting") return <BypassStrategy run={run} onChanged={() => { clearReviewMemoryCache(); refresh(); }} go={go} />;
    const swipes = run.stages?.swipes;
    if (run.status === "running" && (swipes === "pending" || swipes === "running" || swipes === "stale")) return <p className="panel" role="status">Preparing the Shortlist…</p>;
    return <SwipePage onRunChange={refresh} onOpenPlan={() => go("plan")} />;
  }
  // Data and the Plan cannot be bypassed: the Plan opens once this Run has generated it.
  // An approved Plan stays open while its Apply waits for an FPL read-back (the Run is paused).
  if (stage === "plan" && !run?.approved && !(run?.status === "done" && (!run.stages || run.stages.plan === "done"))) return <PlanNotReady run={run} go={go} />;
  if (stage === "plan" || stage === "approval") {
    return <ReviewPage key={finished} view={stage} onView={(view) => go(view)} onEdited={refresh} onApproved={() => {
      go("apply");
      refresh();
    }} />;
  }
  if (stage === "apply") {
    if (!run?.approved) return <Locked message="Approve the Plan before Apply." action="Go to Plan" onAction={() => go("plan")} />;
    return <ApplyStage key={run.run_id} onChanged={refresh} onApprove={() => go("approval")} />;
  }
  return <RetrospectivePage key={gameweek} gameweek={gameweek} onChanged={onReviewChanged} />;
}

function PlanNotReady({ run, go }: { run: Run | null; go: (stage: StageId) => void }) {
  if (!run) return <Locked message="Start now in Data first. The Plan is generated after Swipes." action="Go to Data" onAction={() => go("data")} />;
  if (run.status === "failed") return <Locked message={`The Run failed${run.failure ? `: ${run.failure.message}` : "."} Retry it in Data.`} action="Go to Data" onAction={() => go("data")} />;
  if (run.stages?.plan === "stale") return <Locked message="This Plan is stale: an earlier input changed after it was generated. It is generated again after you review Swipes or continue." action="Go to Swipes" onAction={() => go("swipes")} />;
  if (run.stages?.plan === "running") return <p className="panel" role="status">Preparing the Plan…</p>;
  const next = currentStage(run);
  return <Locked message="The Plan is generated after Swipes or an acknowledged Continue." action={`Go to ${LABELS[next === "plan" ? "swipes" : next]}`} onAction={() => go(next === "plan" ? "swipes" : next)} />;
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
