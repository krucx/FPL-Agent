import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { RunPanel } from "./RunPanel";
import type { BetKind, FormationBound, Options, PlayersIndex, Preferences, Preset } from "./types";
import { PlayerSearch } from "../players/PlayerSearch";
import type { Player } from "../players/search";
import "./preferences.css";

const NO_OPTIONS: Options = { gameweek: null, positions: [] };

function numberOrNull(value: string): number | null {
  return value.trim() === "" ? null : Number(value);
}

type Status = { kind: "idle" } | { kind: "saving" } | { kind: "saved" } | { kind: "error"; message: string };

export function PreferencesPage({ pollMs = 2000 }: { pollMs?: number }) {
  const [prefs, setPrefs] = useState<Preferences | null>(null);
  const [presets, setPresets] = useState<Preset[]>([]);
  const [options, setOptions] = useState<Options>(NO_OPTIONS);
  const [players, setPlayers] = useState<Player[]>([]);
  const [snapshotTime, setSnapshotTime] = useState<string | null>(null);
  const [status, setStatus] = useState<Status>({ kind: "idle" });
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    api<{ preferences: Preferences; presets: Preset[] }>("/preferences")
      .then((r) => {
        setPrefs(r.preferences);
        setPresets(r.presets);
      })
      .catch((e: Error) => setLoadError(e.message));
    api<Options>("/preferences/options")
      .then(setOptions)
      .catch(() => setOptions(NO_OPTIONS));
    api<PlayersIndex>("/players").then((index) => { setPlayers(index.players); setSnapshotTime(index.snapshot_time); }).catch(() => setPlayers([]));
  }, []);

  const playerLabel = useMemo(() => {
    const byId = new Map(players.map((p) => [p.id, `${p.web_name} (${p.club_code})`]));
    return (id: number) => byId.get(id) ?? `player ${id}`;
  }, [players]);

  if (loadError) return <p role="alert">Could not load preferences: {loadError}</p>;
  if (!prefs) return <p>Loading preferences…</p>;

  const update = (patch: Partial<Preferences>) => {
    setPrefs({ ...prefs, ...patch });
    setStatus({ kind: "idle" });
  };

  const save = async () => {
    setStatus({ kind: "saving" });
    try {
      const r = await api<{ preferences: Preferences }>("/preferences", { method: "PUT", body: prefs });
      setPrefs(r.preferences);
      setStatus({ kind: "saved" });
    } catch (e) {
      setStatus({ kind: "error", message: (e as Error).message });
    }
  };

  return (
    <div className="prefs">
      <h2>Preferences</h2>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <fieldset>
          <legend>Strategy</legend>
          <label htmlFor="strategy" className="visually-hidden">
            Strategy
          </label>
          <textarea
            id="strategy"
            rows={4}
            maxLength={2000}
            placeholder="In your own words, e.g. “avoid hits unless a double Gameweek; prefer attacking defenders”"
            value={prefs.strategy}
            onChange={(e) => update({ strategy: e.target.value })}
          />
          <p className="hint">The agent turns this into solver rules each run. Settings below always win.</p>
          <div className="presets">
            {presets.map((p) => (
              <label key={p.key} className="preset">
                <input
                  type="checkbox"
                  checked={prefs.presets.includes(p.key)}
                  onChange={(e) =>
                    update({
                      presets: e.target.checked
                        ? [...prefs.presets, p.key]
                        : prefs.presets.filter((k) => k !== p.key),
                    })
                  }
                />
                <span>
                  <strong>{p.label}</strong>
                  <small>{p.description}</small>
                </span>
              </label>
            ))}
          </div>
        </fieldset>

        <ConvictionBets prefs={prefs} options={options} players={players} label={playerLabel} update={update} />
        {snapshotTime && <p className="hint">Prices as of {new Date(snapshotTime).toLocaleString()}</p>}
        <Formation prefs={prefs} options={options} update={update} />

        <fieldset>
          <legend>Hit policy and Horizon</legend>
          <label>
            <input
              type="checkbox"
              checked={prefs.auto_apply_unapproved}
              onChange={(e) => update({ auto_apply_unapproved: e.target.checked })}
            />
            Auto-apply an unapproved Plan shortly before the Deadline
          </label>
          <p className="hint">
            Off by default. This never applies a Plan with a Hit or Chip. FPL transfers remain manual until their request format is verified.
          </p>
          <div className="row">
            <label>
              Hit margin (points)
              <input
                type="number"
                min={0}
                max={20}
                step={0.5}
                placeholder="default"
                value={prefs.hit_policy.margin ?? ""}
                onChange={(e) => update({ hit_policy: { ...prefs.hit_policy, margin: numberOrNull(e.target.value) } })}
              />
            </label>
            <label>
              Max Hits per Gameweek
              <input
                type="number"
                min={0}
                max={5}
                placeholder="default"
                value={prefs.hit_policy.max_hits ?? ""}
                onChange={(e) =>
                  update({ hit_policy: { ...prefs.hit_policy, max_hits: numberOrNull(e.target.value) } })
                }
              />
            </label>
            <label>
              Horizon (Gameweeks)
              <input
                type="number"
                min={1}
                max={10}
                value={prefs.horizon}
                onChange={(e) => update({ horizon: Number(e.target.value) || 1 })}
              />
            </label>
          </div>
          <p className="hint">
            A Hit is proposed only when it gains this many points beyond its cost. Leave blank to use presets and
            strategy.
          </p>
        </fieldset>

        <div className="actions">
          <button type="submit" disabled={status.kind === "saving"}>
            Save preferences
          </button>
          {status.kind === "saved" && <span className="ok">Saved.</span>}
          {status.kind === "error" && (
            <span role="alert" className="error">
              Not saved: {status.message}
            </span>
          )}
        </div>
      </form>
      <RunPanel pollMs={pollMs} playerLabel={playerLabel} positions={options.positions} />
    </div>
  );
}

interface SectionProps {
  prefs: Preferences;
  options: Options;
  update: (patch: Partial<Preferences>) => void;
}

function ConvictionBets({ prefs, options, players, update, label }: SectionProps & { players: Player[]; label: (id: number) => string }) {
  const [playerId, setPlayerId] = useState<number | null>(null);
  const [kind, setKind] = useState<BetKind>("lock");
  const [until, setUntil] = useState("");
  const taken = new Set(prefs.conviction_bets.map((b) => b.player_id));
  const choices = players.filter((p) => !taken.has(p.id));
  const chosen = choices.find((p) => p.id === playerId);

  const add = () => {
    if (!chosen) return;
    update({
      conviction_bets: [...prefs.conviction_bets, { player_id: chosen.id, kind, until_gw: numberOrNull(until) }],
    });
    setPlayerId(null);
    setUntil("");
  };

  return (
    <fieldset>
      <legend>Conviction bets</legend>
      <p className="hint">A Lock keeps a player in the squad (never sell); a Ban keeps him out.</p>
      {prefs.conviction_bets.length > 0 && (
        <ul className="bets">
          {prefs.conviction_bets.map((b) => (
            <li key={b.player_id}>
              <span className={`tag ${b.kind}`}>{b.kind === "lock" ? "Lock" : "Ban"}</span>{" "}
              <span>
                {b.kind === "lock" ? "Lock" : "Ban"} {label(b.player_id)}
                {b.until_gw ? ` until Gameweek ${b.until_gw}` : ""}
              </span>
              <button
                type="button"
                className="link"
                onClick={() => update({ conviction_bets: prefs.conviction_bets.filter((x) => x !== b) })}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="row">
        <PlayerSearch label="Player" players={choices} selectedId={playerId} onSelect={(p) => setPlayerId(p.id)} placeholder={players.length ? "Start typing a name" : "Fetch a Snapshot first"} />
        <label>
          Bet
          <select value={kind} onChange={(e) => setKind(e.target.value as BetKind)}>
            <option value="lock">Lock</option>
            <option value="ban">Ban</option>
          </select>
        </label>
        <label>
          Until Gameweek
          <input
            type="number"
            min={options.gameweek ?? 1}
            placeholder="no expiry"
            value={until}
            onChange={(e) => setUntil(e.target.value)}
          />
        </label>
        <button type="button" onClick={add} disabled={!chosen}>
          Add bet
        </button>
      </div>
    </fieldset>
  );
}

function Formation({ prefs, options, update }: SectionProps) {
  const bound = (pos: number) => prefs.formation.find((f) => f.position === pos);

  const set = (pos: number, side: "min" | "max", value: string) => {
    const p = options.positions.find((x) => x.id === pos)!;
    const current: FormationBound = bound(pos) ?? { position: pos, min: p.min_play, max: p.max_play };
    const n = numberOrNull(value);
    const next = { ...current, [side]: n ?? (side === "min" ? p.min_play : p.max_play) };
    const rest = prefs.formation.filter((f) => f.position !== pos);
    const isDefault = next.min === p.min_play && next.max === p.max_play;
    update({ formation: isDefault ? rest : [...rest, next].sort((a, b) => a.position - b.position) });
  };

  return (
    <fieldset>
      <legend>Formation</legend>
      {options.positions.length === 0 ? (
        <p className="hint">Positions appear once a Snapshot has been fetched.</p>
      ) : (
        <table className="formation">
          <thead>
            <tr>
              <th scope="col">Position</th>
              <th scope="col">Min starters</th>
              <th scope="col">Max starters</th>
            </tr>
          </thead>
          <tbody>
            {options.positions.map((p) => (
              <tr key={p.id}>
                <th scope="row">{p.name}</th>
                {(["min", "max"] as const).map((side) => (
                  <td key={side}>
                    <input
                      type="number"
                      aria-label={`${p.name} ${side}`}
                      min={p.min_play}
                      max={p.max_play}
                      placeholder={String(side === "min" ? p.min_play : p.max_play)}
                      value={bound(p.id)?.[side] ?? ""}
                      onChange={(e) => set(p.id, side, e.target.value)}
                    />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="hint">Limits come from FPL; leave a box blank for no preference.</p>
    </fieldset>
  );
}
