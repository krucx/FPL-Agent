import { useEffect, useState } from "react";
import { api, ApiError } from "../api";
import type { Checklist, Plan } from "./types";
import { money, signed } from "./format";
import { ChipConfirm } from "../chips/ChipConfirm";
import type { ChipAdvice } from "../chips/types";
import { ChecklistView } from "./ChecklistView";
import { friendlyChipName } from "./PlanSummary";

type Check =
  | { state: "checking" }
  | { state: "valid" }
  | { state: "stale"; reasons: string[]; replacement?: Plan };

export function ApproveScreen({
  plan,
  chip,
  dryRun,
  transfersWriteVerified,
  onBack,
  onUpdatedPlan,
  onApproved,
}: {
  plan: Plan;
  chip: ChipAdvice | null;
  dryRun: boolean;
  transfersWriteVerified: boolean;
  onBack: () => void;
  onUpdatedPlan: (plan: Plan) => void;
  onApproved?: () => void;
}) {
  const [playChip, setPlayChip] = useState(false);
  const [check, setCheck] = useState<Check>({ state: "checking" });
  const [checklist, setChecklist] = useState<Checklist | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api<{ valid: boolean; reasons: string[]; replacement?: Plan }>(`/plans/${plan.id}/check`, {
      method: "POST",
    })
      .then((r) =>
        live &&
        setCheck(
          r.valid
            ? { state: "valid" }
            : { state: "stale", reasons: r.reasons, replacement: r.replacement },
        ),
      )
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [plan.id]);

  async function confirm() {
    try {
      const r = await api<{ checklist: Checklist }>(`/plans/${plan.id}/approve`, {
        method: "POST",
        body: { play_chip: playChip },
      });
      setChecklist(r.checklist);
      onApproved?.();
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        const reasons = (e.detail as { reasons?: string[] }).reasons ?? [];
        try {
          const latest = await api<{ valid: boolean; reasons: string[]; replacement?: Plan }>(
            `/plans/${plan.id}/check`,
            { method: "POST" },
          );
          setCheck({
            state: "stale",
            reasons: latest.reasons.length ? latest.reasons : reasons,
            replacement: latest.replacement,
          });
        } catch {
          setCheck({ state: "stale", reasons });
        }
      } else setError((e as Error).message);
    }
  }

  if (checklist) return <ChecklistView checklist={checklist} />;
  return (
    <section aria-label="Approve">
      <nav className="gw-steps" aria-label="Gameweek steps">
        <a href="/swipe">1 <span>Shortlist</span></a>
        <a href="/">2 <span>Plan</span></a>
        <button type="button" className="button-quiet" aria-current="step">3 <span>Approve</span></button>
      </nav>
      <h2>Approve the Plan</h2>
      <ul className="approve-summary">
        {dryRun && <li>Dry run is enabled: no FPL changes will be sent.</li>}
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
      {plan.chip && chip?.name === plan.chip && (
        <ChipConfirm chip={chip} checked={playChip} onChange={setPlayChip} />
      )}
      {check.state === "checking" && <p role="status">Checking the Plan is still valid…</p>}
      {check.state === "valid" && <p role="status" className="ok">Plan is still valid.</p>}
      {check.state === "stale" && (
        <div role="alert" className="stale">
          <p>This Plan no longer fits FPL&apos;s latest data.</p>
          <ul>
            {check.reasons.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
          {check.replacement && (
            <>
              <h3>Updated Plan diff</h3>
              <p>Before: {transferSummary(plan)}</p>
              <p>After: {transferSummary(check.replacement)}</p>
              <p>Bank after: {money(plan.bank_after)} → {money(check.replacement.bank_after)}</p>
              <p>
                Captain: {plan.captain.name} → {check.replacement.captain.name}; hit cost: {plan.hit_cost} → {check.replacement.hit_cost}
              </p>
              <p>
                Starting XI: {playerSummary(plan.xi)} → {playerSummary(check.replacement.xi)}
              </p>
              <button type="button" className="button-secondary" onClick={() => onUpdatedPlan(check.replacement!)}>
                Review updated Plan
              </button>
            </>
          )}
        </div>
      )}
      {error && <p role="alert">{error}</p>}
      <p className="muted">Approving records your decision only. Nothing is changed on FPL yet.</p>
      <button type="button" className="button-secondary" onClick={onBack}>
        Back
      </button>{" "}
      <button type="button" className="button-primary" disabled={check.state !== "valid"} onClick={confirm}>
        Confirm approval
      </button>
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
