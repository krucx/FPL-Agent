import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { LoadError } from "../ui/LoadError";
import type { Preferences, Preset } from "../preferences/types";

// The saved Strategy defaults, read-only here: they are edited in Settings.
export function StrategyStage() {
  const [data, setData] = useState<{ preferences: Preferences; presets: Preset[] } | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(() => {
    setError("");
    void api<{ preferences: Preferences; presets: Preset[] }>("/preferences").then(setData).catch((e: Error) => setError(e.message));
  }, []);
  useEffect(load, [load]);
  if (error) return <LoadError label="Strategy could not be loaded" message={error} onRetry={load} />;
  if (!data) return <p role="status">Loading Strategy…</p>;
  const { preferences, presets } = data;
  const chosen = presets.filter((preset) => preferences.presets.includes(preset.key)).map((preset) => preset.label);
  return <div className="panel">
    <h2>Strategy</h2>
    <p className="muted">A Run uses your saved defaults.</p>
    <dl className="grid gap-3">
      <div><dt className="font-semibold">Strategy</dt><dd className="m-0 whitespace-pre-wrap break-words">{preferences.strategy || "No Strategy written yet."}</dd></div>
      <div><dt className="font-semibold">Presets</dt><dd className="m-0">{chosen.join(", ") || "None"}</dd></div>
      <div><dt className="font-semibold">Horizon</dt><dd className="m-0">{preferences.horizon} Gameweeks</dd></div>
    </dl>
    <Link className="button-secondary mt-4" to="/settings/strategy">Edit defaults in Settings</Link>
  </div>;
}
