import { useState } from "react";
import { api } from "../api";
import { RUN_CHANGED, runStillAt } from "../data/query";
import type { Run } from "../preferences/types";
import { RetrospectivePage } from "../retro/RetrospectivePage";
import { BusyButton } from "../ui/ActionProgress";

// The previous Gameweek's Retrospective between Data and Strategy: the same saved report as on
// that Gameweek. The Run waits here until the owner selects Done or acknowledges the Bypass.
export function PriorRetrospectiveStage({ run, reviewed, onContinued, onReviewChanged }: {
  run: Run; reviewed: boolean; onContinued: () => void; onReviewChanged: () => void;
}) {
  const [acknowledged, setAcknowledged] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const gameweek = run.prior_retrospective_gameweek!;
  const status = run.stages?.prior_retrospective;

  async function resolve(action: "reviewed" | "bypass") {
    setBusy(true); setError("");
    try {
      if (!(await runStillAt(run))) { setError(RUN_CHANGED); return; }
      await api(`/runs/${run.run_id}/prior-retrospective`, { method: "POST", body: { action, acknowledged: action === "bypass" && acknowledged } });
      onContinued();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  return <>
    <div className="panel">
      <h2 className="mt-0">Gameweek {gameweek} Retrospective</h2>
      {status === "waiting" && (reviewed ? <>
        <p>Reviewed. Its Lessons inform this Plan when Lessons are on in Settings.</p>
        <BusyButton className="button-primary" busy={busy} busyLabel="Continuing…" onClick={() => void resolve("reviewed")}>Continue to Strategy</BusyButton>
      </> : <>
        <p>Gameweek {gameweek} has final results. Review it below and select Done, so this Plan can use its Lessons.</p>
        <div className="warnings" role="group" aria-label="Continue without Retrospective">
          <label className="flex min-h-11 items-center gap-2"><input type="checkbox" checked={acknowledged} onChange={(event) => setAcknowledged(event.target.checked)} />I understand this Plan will not use Gameweek {gameweek}&apos;s Lessons</label>
          <BusyButton className="button-secondary" busy={busy} busyLabel="Continuing…" disabled={!acknowledged} onClick={() => void resolve("bypass")}>Continue without Retrospective</BusyButton>
        </div>
      </>)}
      {status === "bypassed" && <p className="m-0">This Run continued without it and does not use its Lessons. {reviewed ? "Reviewing it later did not change this Run's Plan or Approval." : "It stays pending, and reviewing it later does not change this Run's Plan or Approval."}</p>}
      {status === "done" && <p className="m-0">Reviewed before this Run continued.</p>}
      {error && <p role="alert" className="error">{error}</p>}
    </div>
    <RetrospectivePage key={gameweek} gameweek={gameweek} onChanged={onReviewChanged} />
  </>;
}
