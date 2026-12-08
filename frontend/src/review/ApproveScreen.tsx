import { useState } from "react";
import { api, ApiError } from "../api";
import type { ApplyState, Plan } from "./types";
import { money, signed } from "./format";
import { ChipConfirm } from "../chips/ChipConfirm";
import type { ChipAdvice } from "../chips/types";
import { friendlyChipName } from "./PlanSummary";
import { ActionProgress, BusyButton } from "../ui/ActionProgress";
import { useServerAction } from "../ui/useServerAction";

const APPROVED = "Plan approved. Nothing has been changed on FPL yet.";

function isStale(e: unknown): e is ApiError {
  return e instanceof ApiError && e.status === 409 && Boolean((e.detail as { reasons?: string[] } | null)?.reasons);
}

// What an Approval that was refused found on FPL (the 409 detail). With `plan_changed: false`
// the Plan was rechecked on that data and still stands, so it can be confirmed again.
type Refusal = { reasons: string[]; plan_changed?: boolean; replacement?: Plan };

function stands(refusal: Refusal): boolean {
  return refusal.plan_changed === false && Boolean(refusal.replacement);
}

export function ApproveScreen({
  plan,
  chip,
  dryRun,
  transfersWriteVerified,
  onBack,
  onRefreshed,
  onUpdatedPlan,
  onChipDeclined,
  onApproved,
}: {
  plan: Plan;
  chip: ChipAdvice | null;
  dryRun: boolean;
  transfersWriteVerified: boolean;
  onBack: () => void;
  /** An Approval read newer FPL data, so the review has to be read again. */
  onRefreshed: () => void;
  onUpdatedPlan: (plan: Plan) => void;
  onChipDeclined: (plan: Plan) => void;
  onApproved: (apply: ApplyState) => void;
}) {
  const [playChip, setPlayChip] = useState(false);
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<Refusal | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Confirm Approval reads FPL once; the backend reports each step it is on.
  const approval = useServerAction("approve", {
    title: "Approving the Plan",
    firstStep: "Reading FPL's latest prices and fixtures…",
    // An Approval left running while the owner was away: finish it as if pressed here.
    onFollowedEnd: (action) => {
      if (action.status === "succeeded") void api<ApplyState>("/apply").then(onApproved).catch(() => undefined);
      else onRefreshed();
    },
  });

  // Opening the screen reads nothing from FPL: the Plan is the Run's, with any differences an
  // earlier press found.
  const stale = refused && !stands(refused) ? refused : null;
  const changes = stale ? [] : refused?.reasons ?? plan.changes ?? [];

  async function confirm() {
    setError(null);
    setRefused(null);
    try {
      const r = await approval.run(
        () => api<ApplyState>(`/plans/${plan.id}/approve`, { method: "POST", body: { play_chip: playChip } }),
        {
          success: APPROVED,
          failure: (e) => {
            if (!isStale(e)) return `Nothing was approved: ${(e as Error).message}`;
            return stands(e.detail as Refusal)
              ? "FPL's data changed, so nothing was approved yet. Read what changed, then confirm again."
              : "This Plan no longer fits FPL's latest data, so it was not approved.";
          },
        },
      );
      onApproved(r);
    } catch (e) {
      if (!isStale(e)) return;
      setRefused(e.detail as Refusal);
      onRefreshed();
    }
  }

  // Declining the Chip is a Plan edit: the Plan is recalculated without it before Approval.
  async function declineChip() {
    setBusy(true);
    setError(null);
    try {
      onChipDeclined(await api<Plan>(`/plans/${plan.id}/edit`, { method: "POST", body: { chip: null } }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const chipLabel = plan.chip ? friendlyChipName(chip?.label ?? plan.chip) : null;
  return (
    <section aria-label="Approve">
      <h2>Approve the Plan</h2>
      <ul className="approve-summary">
        {dryRun && <li>Dry run is on: Apply will not send changes to FPL.</li>}
        {plan.transfers.length > 0 && !transfersWriteVerified && (
          <li>
            Transfers stay on the manual checklist until FPL&apos;s transfer request is verified.
          </li>
        )}
        {plan.transfers.map((t) => (
          <li key={t.in.id}>
            {t.out.name} ({money(t.out.price)}) → {t.in.name} ({money(t.in.price)})
          </li>
        ))}
        <li>Bank after: {money(plan.bank_after)}</li>
        <li>Hit cost: {plan.hit_cost === 0 ? "none" : `−${plan.hit_cost} points`}</li>
        <li>
          Captain {plan.captain.name}, vice-captain {plan.vice_captain.name}
        </li>
        <li>Starting XI: {playerSummary(plan.xi)}</li>
        <li>Bench order: {playerSummary(plan.bench)}</li>
        <li>Chip: {plan.chip ? friendlyChipName(chip?.label ?? plan.chip) : "None"}</li>
        <li>
          Projected {plan.projected_points.toFixed(1)} vs {plan.keep_points.toFixed(1)} keeping the
          current team ({signed(plan.net_gain)} {plan.hit_cost > 0 ? "after the hit" : "net"})
        </li>
      </ul>
      {plan.warnings.length > 0 && (
        <div role="alert" className="warnings">
          <h3>Warnings</h3>
          <ul>
            {plan.warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </div>
      )}
      {chipLabel && (
        <ChipConfirm
          label={chipLabel}
          reason={chip?.name === plan.chip ? chip.reason : null}
          checked={playChip}
          busy={busy || approval.busy}
          onChange={setPlayChip}
          onDecline={() => void declineChip()}
        />
      )}
      {changes.length > 0 && (
        <div role="status" aria-label="FPL changes since this Plan was prepared" className="warnings">
          <p>FPL&apos;s data changed since this Plan was prepared:</p>
          <ul>
            {changes.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
          <p>The Plan shown here was rechecked on that data. Check it, then confirm.</p>
        </div>
      )}
      {stale && (
        <div role="alert" className="stale">
          <p>This Plan no longer fits FPL&apos;s latest data.</p>
          <ul>
            {stale.reasons.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
          {stale.replacement && (
            <>
              <h3>Updated Plan diff</h3>
              <p>Before: {transferSummary(plan)}</p>
              <p>After: {transferSummary(stale.replacement)}</p>
              <p>Bank after: {money(plan.bank_after)} → {money(stale.replacement.bank_after)}</p>
              <p>
                Captain: {plan.captain.name} → {stale.replacement.captain.name}; hit cost: {plan.hit_cost} → {stale.replacement.hit_cost}
              </p>
              <p>
                Starting XI: {playerSummary(plan.xi)} → {playerSummary(stale.replacement.xi)}
              </p>
              <button type="button" className="button-secondary" onClick={() => onUpdatedPlan(stale.replacement!)}>
                Review updated Plan
              </button>
            </>
          )}
        </div>
      )}
      {error && <p role="alert">{error}</p>}
      <p className="muted">
        Confirm approval first checks FPL&apos;s latest data. Approving records this Plan and your
        Chip choice only. Nothing is changed on FPL: Apply asks for its own confirmation next.
      </p>
      <button type="button" className="button-secondary" onClick={onBack}>
        Back
      </button>{" "}
      <BusyButton
        className="button-primary"
        busy={approval.busy}
        busyLabel="Approving…"
        disabled={stale !== null || busy || (chipLabel !== null && !playChip)}
        onClick={() => void confirm()}
      >
        Confirm approval
      </BusyButton>
      {approval.view && (
        <div className="approve-progress">
          <ActionProgress {...approval.view} headingLevel={3} completedNoun="step">
            {approval.view.status === "failed" && (
              <p>
                {stale
                  ? "Review what changed above, then use the updated Plan or go back to the Plan."
                  : refused
                    ? "Read what changed above, then press Confirm approval again."
                    : "Press Confirm approval to try again. If FPL is unreachable, try again in a minute."}
              </p>
            )}
            {approval.view.status === "succeeded" && (
              <p><a className="button-secondary inline-block" href="/?stage=apply">Go to Apply</a></p>
            )}
          </ActionProgress>
        </div>
      )}
    </section>
  );
}

function transferSummary(plan: Plan): string {
  return plan.transfers.length
    ? plan.transfers.map((t) => `${t.out.name} → ${t.in.name}`).join(", ")
    : "no transfers";
}

function playerSummary(players: Plan["xi"]): string {
  return players.map((player) => player.name).join(", ");
}
