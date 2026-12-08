import { useCallback, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { afterMutation, setQueryData, useQuery } from "../data/query";
import { LoadError } from "../ui/LoadError";
import type { Preferences, Preset, Run, StrategyOverride } from "../preferences/types";
import { BusyButton, Spinner } from "../ui/ActionProgress";

// The Strategy a Run plans with: the saved default from Settings, or a Gameweek-only override.
// Continuing unchanged keeps the default. An override never changes Settings.
export function StrategyStage({ run, onChanged }: { run: Run | null; onChanged: (run: Run) => void }) {
  const query = useQuery<{ preferences: Preferences; presets: Preset[] }>("/preferences");
  const data = query.data ?? null;
  const error = !data && query.error ? query.error.message : "";
  const [editing, setEditing] = useState<StrategyOverride | null>(null);
  const [busy, setBusy] = useState(false);
  const [saveError, setSaveError] = useState("");
  const refresh = query.refresh;
  const load = useCallback(() => { void refresh().catch(() => undefined); }, [refresh]);
  if (error) return <LoadError label="Strategy could not be loaded" message={error} onRetry={load} />;
  if (!data) return <p role="status">Loading Strategy…</p>;

  const { preferences, presets } = data;
  const override = run?.strategy_override ?? null;
  const active: StrategyOverride = override ?? { strategy: preferences.strategy, presets: preferences.presets, horizon: preferences.horizon };
  const waiting = run?.stages?.strategy === "waiting";
  const passed = run?.stages?.strategy === "done" || run?.stages?.strategy === "bypassed" || run?.status === "done";
  // A failed or missing Run has no Strategy to set. After Approval a change withdraws it, except
  // while an Apply waits for its FPL read-back.
  const unverified = run?.apply_outcome?.phase === "before_write";
  const changeable = Boolean(run) && !unverified && run?.status !== "failed" && run?.status !== "running" && (waiting || passed);
  const labels = (keys: string[]) => presets.filter((preset) => keys.includes(preset.key)).map((preset) => preset.label).join(", ") || "None";

  async function choose(body: { override?: StrategyOverride | null }) {
    if (!run) return;
    setBusy(true); setSaveError("");
    try {
      const updated = await api<Run>(`/runs/${run.run_id}/strategy`, { method: "POST", body });
      setQueryData("/runs/latest", updated);
      void afterMutation("strategy");
      onChanged(updated);
      setEditing(null);
    } catch (e) { setSaveError((e as Error).message); }
    finally { setBusy(false); }
  }

  return <div className="panel">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="m-0">Strategy</h2>
      <span className="rounded-full border border-border px-2 py-0.5 text-sm font-semibold">{override ? "This Gameweek only" : "Saved default"}</span>
    </div>
    {!run && <p className="hint">Start now in Data first. This Gameweek&apos;s Run reviews its Strategy here.</p>}
    {run?.status === "running" && passed && <p className="hint" role="status">Recomputing the Shortlist with this Strategy…</p>}
    {unverified && <p className="hint" role="status">Apply is waiting for an FPL read-back. Check FPL in Apply before changing Strategy.</p>}
    {editing ? <form className="strategy-form mt-3 grid gap-3" onSubmit={(event) => { event.preventDefault(); void choose({ override: editing }); }}>
      {passed && <p className="warnings" role="status">Changing Strategy now makes Swipes and the Plan become stale. They are recomputed from this Run&apos;s data, and you review Swipes again.{run?.approved && " It also withdraws the Plan's Approval: approve and Apply the new Plan again. A team already applied on FPL is not changed until you do."}</p>}
      <label className="grid gap-1 font-semibold">Strategy for this Gameweek
        <textarea className="min-h-24 font-normal" maxLength={2000} value={editing.strategy} onChange={(event) => setEditing({ ...editing, strategy: event.target.value })} />
      </label>
      <fieldset className="m-0 grid gap-1 border-0 p-0"><legend className="font-semibold">Presets</legend>
        {presets.map((preset) => <label key={preset.key} className="flex min-h-11 items-center gap-2">
          <input type="checkbox" checked={editing.presets.includes(preset.key)} onChange={(event) => setEditing({ ...editing, presets: event.target.checked ? [...editing.presets, preset.key] : editing.presets.filter((key) => key !== preset.key) })} />
          {preset.label}
        </label>)}
      </fieldset>
      <label className="grid max-w-48 gap-1 font-semibold">Horizon (Gameweeks)
        <input type="number" min={1} max={10} required className="min-h-11 font-normal" value={Number.isNaN(editing.horizon) ? "" : editing.horizon} onChange={(event) => setEditing({ ...editing, horizon: event.target.valueAsNumber })} />
      </label>
      {saveError && <p role="alert" className="error">{saveError}</p>}
      <div className="flex flex-wrap gap-2">
        <button type="submit" className="button-primary busy-button" disabled={busy} aria-busy={busy}>{busy && <Spinner />}{busy ? "Saving…" : "Use for this Gameweek"}</button>
        <button type="button" className="button-quiet" disabled={busy} onClick={() => setEditing(null)}>Cancel</button>
      </div>
    </form> : <>
      <dl className="mt-3 grid gap-3">
        <div><dt className="font-semibold">Strategy</dt><dd className="m-0 whitespace-pre-wrap break-words">{active.strategy || "No Strategy written yet."}</dd></div>
        <div><dt className="font-semibold">Presets</dt><dd className="m-0">{labels(active.presets)}</dd></div>
        <div><dt className="font-semibold">Horizon</dt><dd className="m-0">{active.horizon} Gameweeks</dd></div>
      </dl>
      {saveError && <p role="alert" className="error">{saveError}</p>}
      <div className="mt-4 flex flex-wrap gap-2">
        {waiting && <BusyButton className="button-primary" busy={busy} busyLabel="Continuing…" onClick={() => void choose(override ? { override } : {})}>Continue with this Strategy</BusyButton>}
        {changeable && <button type="button" className="button-secondary" disabled={busy} onClick={() => setEditing(active)}>Change for this Gameweek</button>}
        {changeable && override && <button type="button" className="button-quiet" disabled={busy} onClick={() => void choose({ override: null })}>Use the saved default</button>}
        <Link className="button-quiet" to="/settings/strategy">Edit defaults in Settings</Link>
      </div>
    </>}
  </div>;
}
