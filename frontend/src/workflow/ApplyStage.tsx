import { useCallback, useState } from "react";
import { ApiError, api } from "../api";
import { money } from "../review/format";
import type { ApplyState } from "../review/types";
import { LoadError } from "../ui/LoadError";
import { afterMutation, invalidate, setQueryData, stillCurrent, useQuery } from "../data/query";
import { ActionProgress, BusyButton } from "../ui/ActionProgress";
import { useServerAction } from "../ui/useServerAction";

function conflict(e: unknown) {
  return e instanceof ApiError && e.status === 409 && typeof e.detail === "object"
    ? e.detail as { reasons?: string[]; code?: string; message?: string } | null
    : null;
}

function failure(e: unknown): string {
  const detail = conflict(e);
  return detail?.reasons?.join(" ") ?? detail?.message ?? (e as Error).message;
}

const PHASE_LABELS: Record<ApplyState["phase"], string> = {
  approved: "Approved · not applied yet",
  before_write: "Unverified · waiting for an FPL read-back",
  incomplete: "Incomplete · FPL still differs",
  verified: "Applied and confirmed",
};

// Apply: the exact FPL changes, a separate explicit confirmation to write them, and the manual
// checklist. Either way, Apply completes only when FPL is read back and matches the approved Plan.
export const APPLY_CHANGED = "Apply changed since this page was shown, so nothing was sent to FPL. The latest state is shown: check it before you apply.";

export function ApplyStage({ onChanged, onApprove, onOverBudget }: {
  onChanged: () => void; onApprove: () => void; onOverBudget: () => void;
}) {
  const query = useQuery<ApplyState>("/apply");
  const state = query.data ?? null;
  const missing = query.error instanceof ApiError && query.error.status === 404;
  const loadError = !state && !missing && query.error ? query.error.message : "";
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [pressed, setPressed] = useState<"confirm" | "check" | null>(null);
  const refresh = query.refresh;
  const load = useCallback(() => { void refresh().catch(() => undefined); }, [refresh]);
  // Writing and reading back take a while: the backend reports each step.
  const writing = useServerAction("apply", {
    title: "Applying to FPL",
    firstStep: "Checking the approved Plan is still current…",
    onFollowedEnd: () => { void afterMutation("apply"); onChanged(); },
  });

  async function act(path: string, body: unknown, method: "POST" | "PUT" = "POST") {
    setBusy(true); setError("");
    try {
      setQueryData("/apply", await api<ApplyState>(path, { method, body }));
      setConfirmed(false);
    } catch (e) {
      setError(failure(e));
      load();
    } finally {
      // A checklist tick changes only the Apply state, which the answer already holds.
      setBusy(false);
      onChanged();
    }
  }

  // Apply and Check FPL: long FPL reads and writes, shown step by step.
  async function work(kind: "confirm" | "check", body: unknown) {
    setPressed(kind); setError("");
    if (kind === "confirm" && state) {
      setBusy(true);
      // A write acts on the state the owner saw: read it again first, and stop if it moved.
      const shown = state;
      const same = await stillCurrent<ApplyState>("/apply", (fresh) => fresh.plan_id === shown.plan_id && fresh.phase === shown.phase
        && fresh.valid === shown.valid && fresh.outcome?.check_id === shown.outcome?.check_id).catch((e: unknown) => { setError(failure(e)); return null; });
      setBusy(false);
      if (!same) {
        setConfirmed(false);
        if (same === false) setError(APPLY_CHANGED);
        onChanged();
        return;
      }
    }
    try {
      setQueryData("/apply", await writing.run(() => api<ApplyState>(`/apply/${kind}`, { method: "POST", body }), {
        ...(kind === "check"
          ? { title: "Checking FPL", firstStep: "Reading your team back from FPL…", success: "FPL was read back. The result is shown above." }
          : { success: "Apply finished. The FPL read-back result is shown above." }),
        failure,
      }));
      setConfirmed(false);
      void afterMutation("apply");
    } catch (e) {
      const detail = conflict(e);
      if (detail?.code === "over_budget") {
        setConfirmed(false);
        // The saved Plan now has new prices. Drop the old copy before opening it.
        setQueryData("/review", undefined);
        setQueryData("/apply", undefined);
        onOverBudget();
        return;
      }
      if (detail?.reasons) {
        // FPL changed: nothing was written and the Approval is withdrawn. Keep the differences
        // on screen, and let Approval open on the data just read.
        setConfirmed(false);
        const reasons = detail.reasons;
        setQueryData<ApplyState>("/apply", (shown) => shown && { ...shown, valid: false, reasons });
        void invalidate(["/runs*", "/review"]);
      } else void afterMutation("apply");
    }
    onChanged();
  }

  // Which button is working: the one pressed here, or the action followed after coming back.
  const checking = pressed === "check" || (pressed === null && writing.view?.title === "Checking FPL");

  if (loadError) return <LoadError label="Apply could not be loaded" message={loadError} onRetry={load} />;
  if (missing) return <div className="panel"><h2>Apply</h2><p>Approve the Plan before Apply.</p><button type="button" className="button-secondary" onClick={onApprove}>Go to Approval</button></div>;
  // A write in progress holds the Apply state until FPL is read back: show its steps meanwhile.
  if (!state) return writing.view ? <section aria-label="Apply" className="panel grid gap-4"><ActionProgress {...writing.view} headingLevel={3} completedNoun="step" /></section> : <p role="status">Loading Apply…</p>;

  const { changes, outcome, phase } = state;
  const writable = !state.dry_run && state.valid && (phase === "approved" || (phase === "incomplete" && outcome?.status === "mismatch"));
  const transfersByHand = changes.transfers.length > 0 && !state.transfers_write_verified;
  const done = new Set(state.checklist.done);
  const toggle = (n: number) => {
    const next = done.has(n) ? [...done].filter((x) => x !== n) : [...done, n];
    setQueryData("/apply", { ...state, checklist: { ...state.checklist, done: next } });
    void act("/apply/checklist", { plan_id: state.plan_id, done: next }, "PUT");
  };

  return <section aria-label="Apply" className="panel grid gap-4">
    <header className="flex flex-wrap items-baseline justify-between gap-2">
      <h2 className="m-0">Apply</h2>
      <span className="run-status" data-phase={phase}>{PHASE_LABELS[phase]}</span>
    </header>

    {!state.valid && <div role="alert" className="warnings">
      <p>The approved Plan no longer stands, so it needs a fresh Approval before Apply.</p>
      <ul>{state.reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul>
      <button type="button" className="button-secondary mb-2" onClick={onApprove}>Go to Approval</button>
    </div>}

    {phase === "verified" && <p role="status" className="ok font-semibold">FPL read-back matches the approved Plan. Apply is complete.</p>}
    {phase === "before_write" && <div role="alert" className="warnings">
      <p className="font-semibold">Apply is unverified.</p>
      <p>{outcome?.message ?? "A write was sent and its result is not known yet."} Nothing is written again until FPL is read back.</p>
    </div>}
    {phase === "incomplete" && outcome?.status === "mismatch" && <div role="alert" className="warnings">
      <p className="font-semibold">{outcome.message}</p>
      <p>Still different on FPL:</p>
      <ul>{outcome.differences.map((difference) => <li key={difference}>{difference}</li>)}</ul>
    </div>}
    {phase !== "before_write" && outcome?.status === "unavailable" && <p role="alert" className="warnings">{outcome.message}</p>}
    {error && <p role="alert" className="error">{error}</p>}

    <section aria-labelledby="apply-changes">
      <h3 id="apply-changes" className="font-semibold">Changes to make on FPL</h3>
      <dl className="m-0 grid gap-2 [&_dd]:m-0 [&_dt]:font-semibold [&>div]:grid [&>div]:gap-x-4 sm:[&>div]:grid-cols-[9rem_1fr]">
        <div><dt>Transfers</dt><dd>{changes.transfers.length ? <ul className="m-0">{changes.transfers.map((t) => <li key={t.in.id}>{t.out.name} ({money(t.out.price)}) → {t.in.name} ({money(t.in.price)})</li>)}</ul> : "None"}</dd></div>
        <div><dt>Starting XI</dt><dd>{changes.xi.map((p) => p.name).join(", ")}</dd></div>
        <div><dt>Bench order</dt><dd>{changes.bench.map((p) => p.name).join(", ")}</dd></div>
        <div><dt>Captain</dt><dd>{changes.captain.name}</dd></div>
        <div><dt>Vice-captain</dt><dd>{changes.vice_captain.name}</dd></div>
        <div><dt>Chip</dt><dd>{state.chip ? `${state.chip.label} (confirmed at Approval)` : "None"}</dd></div>
        <div><dt>Hit cost</dt><dd>{changes.hit_cost ? `−${changes.hit_cost} points` : "None"}</dd></div>
        <div><dt>Bank after</dt><dd>{money(changes.bank_after)}</dd></div>
      </dl>
    </section>

    {writing.view && <ActionProgress {...writing.view} headingLevel={3} completedNoun="step">
      {writing.view.status === "failed" && <p>{state.valid ? "Nothing more is sent to FPL. Check the Apply status above, then try again or use the checklist below." : "Nothing was sent to FPL. Approve the Plan again before Apply."}</p>}
    </ActionProgress>}

    {phase !== "verified" && <fieldset className="grid gap-2 rounded-lg border border-border p-3" disabled={busy || writing.busy}>
      <legend className="px-1 font-semibold">Apply to FPL</legend>
      {state.dry_run
        ? <p>Dry run is on, so the app sends nothing to FPL. Apply by hand with the checklist below, then check FPL.</p>
        : transfersByHand && <p>Make the transfers by hand on FPL first: the app does not send transfers until FPL&apos;s transfer request is verified. Apply then sets the lineup, captains and Chip.</p>}
      {!state.dry_run && phase === "before_write" && <p>Check FPL to find out what reached your team. A write can be confirmed again only after that.</p>}
      {!state.dry_run && phase !== "before_write" && <>
        <label className="flex min-h-11 items-center gap-2">
          <input type="checkbox" checked={confirmed} disabled={!writable} onChange={(event) => setConfirmed(event.target.checked)} />
          {phase === "incomplete" ? "I confirm writing the remaining changes above to my FPL team" : "I confirm writing these changes to my FPL team"}
        </label>
        <p><BusyButton className="button-primary" busy={(writing.busy || (busy && pressed === "confirm")) && !checking} busyLabel="Applying…" disabled={!writable || !confirmed || writing.busy} onClick={() => void work("confirm", { plan_id: state.plan_id, confirm: true, check_id: phase === "incomplete" ? outcome?.check_id : undefined })}>
          {phase === "incomplete" ? "Apply remaining changes" : "Apply to FPL"}
        </BusyButton></p>
      </>}
    </fieldset>}

    <section aria-label="Manual checklist" className="grid gap-2">
      <h3 className="m-0 font-semibold">{phase === "verified" ? "Manual checklist" : state.dry_run ? "Apply it by hand" : "Or apply it by hand"}</h3>
      <p className="m-0"><a className="button-secondary inline-block" href={state.checklist.fpl_url} target="_blank" rel="noreferrer">Open the FPL transfers page</a></p>
      <ol className="m-0 grid gap-1 pl-5">
        {state.checklist.steps.map((step) => <li key={step.n}>
          <label className="flex min-h-11 items-start gap-2 py-1">
            <input type="checkbox" className="mt-1" checked={done.has(step.n)} onChange={() => toggle(step.n)} />
            <span>{step.text}</span>
          </label>
        </li>)}
      </ol>
      <p className="muted m-0">Ticks are saved. Apply is complete only when FPL is read back and matches the approved Plan.</p>
      <p className="m-0"><BusyButton className={phase === "before_write" ? "button-primary" : "button-secondary"} busy={writing.busy && checking} busyLabel="Checking FPL…" disabled={busy || writing.busy} onClick={() => void work("check", { plan_id: state.plan_id })}>
        {phase === "verified" ? "Check FPL again" : "Check FPL"}
      </BusyButton></p>
      {outcome?.checked_at && outcome.status !== "writing" && <p className="muted m-0">Last checked {new Date(outcome.checked_at).toLocaleString()}.</p>}
    </section>
  </section>;
}
