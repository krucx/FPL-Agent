import { useEffect, useMemo, useRef, useState } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import * as Dialog from "@radix-ui/react-dialog";
import { api } from "../api";
import { Avatar, PlayerSearch } from "../players/PlayerSearch";
import type { Player } from "../players/search";
import type { BetKind, Options, Preferences, Preset } from "./types";
import "./preferences.css";

type Status = "saved" | "error" | "saving" | null;
type Item = { id: string; label: string; section: string };
const items: Item[] = [
  { id: "strategy", label: "Strategy and presets", section: "Preferences" },
  { id: "bets", label: "Conviction bets", section: "Preferences" },
  { id: "formation", label: "Formation", section: "Preferences" },
  { id: "transfers", label: "Transfers and hits", section: "Preferences" },
  { id: "reminders", label: "Reminders and automation", section: "Agent and app" },
  { id: "ai", label: "AI and Lessons", section: "Agent and app" },
  { id: "appearance", label: "Appearance and connection", section: "Agent and app" },
];
const emptyOptions: Options = { gameweek: null, positions: [] };
const phrases = ["Prefer players with strong upcoming fixtures.", "Avoid Hits unless the long-term gain is clear.", "Prioritise secure starters."];

export function PreferencesPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const active = location.pathname.split("/").filter(Boolean).at(-1) ?? "strategy";
  const [prefs, setPrefs] = useState<Preferences | null>(null);
  const latest = useRef<Preferences | null>(null);
  const [presets, setPresets] = useState<Preset[]>([]);
  const [options, setOptions] = useState<Options>(emptyOptions);
  const [players, setPlayers] = useState<Player[]>([]);
  const [status, setStatus] = useState<Status>(null);
  const [error, setError] = useState("");
  const [undoValue, setUndoValue] = useState<Preferences | null>(null);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [selectedPlayer, setSelectedPlayer] = useState<Player | null>(null);
  const [betKind, setBetKind] = useState<BetKind>("lock");
  const [until, setUntil] = useState("");
  const [presetHelp, setPresetHelp] = useState<string | null>(null);
  const saveQueue = useRef<Promise<void>>(Promise.resolve());
  const sequence = useRef(0);
  const activeItem = items.find((item) => item.id === active) ?? items[0]!;

  useEffect(() => {
    if (location.pathname === "/settings" || location.pathname === "/settings/") navigate("/settings/strategy", { replace: true });
    if (!items.some((item) => item.id === active)) navigate("/settings/strategy", { replace: true });
  }, [active, location.pathname, navigate]);
  useEffect(() => {
    api<{ preferences: Preferences; presets: Preset[] }>("/preferences").then((data) => {
      latest.current = data.preferences; setPrefs(data.preferences); setPresets(data.presets);
    }).catch((reason: Error) => setError(`Could not load preferences: ${reason.message}`));
    api<Options>("/preferences/options").then(setOptions).catch(() => setOptions(emptyOptions));
    api<{ players: Player[] }>("/players").then((index) => setPlayers(index.players)).catch(() => setPlayers([]));
  }, []);

  const persist = (next: Preferences, previous: Preferences) => {
    const id = ++sequence.current;
    latest.current = next;
    setPrefs(next);
    setStatus("saving"); setError(""); setUndoValue(previous);
    saveQueue.current = saveQueue.current.then(async () => {
      try {
        const result = await api<{ preferences: Preferences }>("/preferences", { method: "PUT", body: next });
        if (sequence.current === id) { latest.current = result.preferences; setPrefs(result.preferences); setStatus("saved"); }
      } catch (reason) {
        if (sequence.current === id) {
          latest.current = previous; setPrefs(previous); setStatus("error"); setError((reason as Error).message);
        }
      }
    });
  };
  const commit = (patch: Partial<Preferences>) => {
    const previous = latest.current;
    if (!previous) return;
    persist({ ...previous, ...patch }, previous);
  };
  const undo = () => {
    const previous = undoValue;
    const current = latest.current;
    if (!previous || !current) return;
    persist(previous, current); setUndoValue(null);
  };
  const playerById = useMemo(() => new Map(players.map((player) => [player.id, player])), [players]);

  if (error.startsWith("Could not load") && !prefs) return <p role="alert">{error}</p>;
  if (!prefs) return <p>Loading preferences…</p>;

  const body = () => {
    if (active === "strategy") return <Strategy prefs={prefs} presets={presets} help={presetHelp} setHelp={setPresetHelp} onText={(text) => setPrefs((current) => current ? { ...current, strategy: text } : current)} onTextBlur={() => commit({ strategy: prefs.strategy })} onPreset={(key) => commit({ presets: prefs.presets.includes(key) ? prefs.presets.filter((item) => item !== key) : [...prefs.presets, key] })} />;
    if (active === "bets") return <section className="settings-card"><div className="section-title"><div><p className="eyebrow">PREFERENCES</p><h2>Conviction bets</h2></div><Dialog.Root open={dialogOpen} onOpenChange={setDialogOpen}><Dialog.Trigger asChild><button className="button-primary" type="button">Add a player</button></Dialog.Trigger><Dialog.Portal><Dialog.Overlay className="dialog-overlay" /><Dialog.Content className="settings-dialog"><Dialog.Title>Add a Conviction bet</Dialog.Title><Dialog.Description>Choose a player and decide whether to Lock or Ban them.</Dialog.Description><PlayerSearch label="Player" players={players.filter((player) => !prefs.conviction_bets.some((bet) => bet.player_id === player.id))} selectedId={selectedPlayer?.id} onSelect={setSelectedPlayer} placeholder={players.length ? "Search players" : "Fetch a Snapshot first"} /><div className="control-row"><label>Bet<select value={betKind} onChange={(event) => setBetKind(event.target.value as BetKind)}><option value="lock">Lock</option><option value="ban">Ban</option></select></label><label>Until Gameweek<select value={until} onChange={(event) => setUntil(event.target.value)}><option value="">No expiry</option>{Array.from({ length: Math.max(1, prefs.horizon + 1) }, (_, index) => (options.gameweek ?? 1) + index).map((gw) => <option key={gw} value={gw}>{gw}</option>)}</select></label></div><div className="dialog-actions"><Dialog.Close asChild><button className="button-secondary" type="button">Cancel</button></Dialog.Close><button type="button" className="button-primary" disabled={!selectedPlayer} onClick={() => { commit({ conviction_bets: [...prefs.conviction_bets, { player_id: selectedPlayer!.id, kind: betKind, until_gw: until ? Number(until) : null }] }); setSelectedPlayer(null); setUntil(""); setDialogOpen(false); }}>Add bet</button></div></Dialog.Content></Dialog.Portal></Dialog.Root></div><p className="hint">A Lock keeps a player in your squad; a Ban keeps them out. Changes apply from the next Run.</p><ul className="bet-list">{prefs.conviction_bets.map((bet) => { const player = playerById.get(bet.player_id); return <li key={bet.player_id}>{player && <Avatar player={player} size="small" />}<strong>{player?.web_name ?? `Player ${bet.player_id}`}</strong><div className="bet-controls"><button type="button" aria-pressed={bet.kind === "lock"} className={bet.kind === "lock" ? "selected" : ""} onClick={() => commit({ conviction_bets: prefs.conviction_bets.map((item) => item.player_id === bet.player_id ? { ...item, kind: "lock" } : item) })}>Lock</button><button type="button" aria-pressed={bet.kind === "ban"} className={bet.kind === "ban" ? "selected" : ""} onClick={() => commit({ conviction_bets: prefs.conviction_bets.map((item) => item.player_id === bet.player_id ? { ...item, kind: "ban" } : item) })}>Ban</button></div><label className="until-field">Until<select aria-label={`Until Gameweek for ${player?.web_name ?? bet.player_id}`} value={bet.until_gw ?? ""} onChange={(event) => commit({ conviction_bets: prefs.conviction_bets.map((item) => item.player_id === bet.player_id ? { ...item, until_gw: event.target.value ? Number(event.target.value) : null } : item) })}><option value="">No expiry</option>{Array.from({ length: Math.max(1, prefs.horizon + 1) }, (_, index) => (options.gameweek ?? 1) + index).map((gw) => <option key={gw} value={gw}>{gw}</option>)}</select></label><button className="remove-button" type="button" onClick={() => commit({ conviction_bets: prefs.conviction_bets.filter((item) => item.player_id !== bet.player_id) })}>Remove</button></li>; })}</ul></section>;
    if (active === "formation") return <Formation prefs={prefs} options={options} onChange={(formation) => commit({ formation })} />;
    if (active === "transfers") return <Transfers prefs={prefs} onHorizon={(horizon) => commit({ horizon })} onHit={(hit_policy) => commit({ hit_policy })} />;
    return <section className="settings-card"><p className="eyebrow">AGENT AND APP</p><h2>{activeItem.label}</h2><p>Coming soon</p><p className="hint">These settings will be available in a later update.</p></section>;
  };

  return <div className="settings-page"><header className="page-heading"><p className="eyebrow">SETTINGS</p><h1>Settings</h1><p>Shape how each recommendation Run fits your approach.</p><Link className="run-link" to="/run">Start a Run →</Link></header>
    <div className="settings-layout"><aside className="settings-nav" aria-label="Settings sections">{["Preferences", "Agent and app"].map((group) => <details key={group} open><summary>{group}</summary><nav aria-label={group}>{items.filter((item) => item.section === group).map((item) => <NavLink key={item.id} to={`/settings/${item.id}`} aria-current={active === item.id ? "page" : undefined}>{item.label}</NavLink>)}</nav></details>)}</aside>
      <main className="settings-content"><p className="applies-note">Each change applies from the next Run.</p>{error && !error.startsWith("Could not load") && <p className="inline-error" role="alert">Not saved: {error}. Your previous value is still in place.</p>}{body()}{active === "strategy" && <p className="strategy-footer">Preferences always take precedence over the strategy interpretation.</p>}</main>
    </div>{status === "saved" && <div className="save-toast" role="status"><span>Saved</span>{undoValue && <button type="button" onClick={undo}>Undo</button>}</div>}{status === "saving" && <p className="save-indicator" role="status">Saving…</p>}
  </div>;
}

function Strategy({ prefs, presets, help, setHelp, onText, onTextBlur, onPreset }: { prefs: Preferences; presets: Preset[]; help: string | null; setHelp: (key: string | null) => void; onText: (text: string) => void; onTextBlur: () => void; onPreset: (key: string) => void }) {
  const insert = (phrase: string) => { const text = prefs.strategy.trim(); onText(`${text}${text ? " " : ""}${phrase}`.slice(0, 2000)); };
  return <section className="settings-card"><p className="eyebrow">PREFERENCES</p><h2>Strategy and presets</h2><label className="field-label" htmlFor="strategy">Strategy</label><textarea id="strategy" maxLength={2000} rows={5} value={prefs.strategy} onChange={(event) => onText(event.target.value)} onBlur={onTextBlur} placeholder="Describe what matters to you in a recommendation…"/><div className="field-meta"><span>Strategy is interpreted for each Run.</span><span>{prefs.strategy.length}/2000</span></div><div className="phrase-list" aria-label="Example phrases">{phrases.map((phrase) => <button key={phrase} type="button" className="phrase-chip" onClick={() => insert(phrase)}>+ {phrase}</button>)}</div><h3>Presets</h3><div className="preset-chips">{presets.map((preset) => <div className="preset-item" key={preset.key}><button type="button" aria-pressed={prefs.presets.includes(preset.key)} className={`preset-chip ${prefs.presets.includes(preset.key) ? "selected" : ""}`} onClick={() => onPreset(preset.key)}>{preset.label}</button><button className="help-button" type="button" aria-label={`About ${preset.label}`} aria-expanded={help === preset.key} onClick={() => setHelp(help === preset.key ? null : preset.key)}>ⓘ</button>{help === preset.key && <p className="preset-description" role="note">{preset.description}</p>}</div>)}</div></section>;
}

function Formation({ prefs, options, onChange }: { prefs: Preferences; options: Options; onChange: (formation: Preferences["formation"]) => void }) {
  const value = (id: number, side: "min" | "max") => prefs.formation.find((item) => item.position === id)?.[side] ?? options.positions.find((position) => position.id === id)?.[side === "min" ? "min_play" : "max_play"] ?? 0;
  const positions = options.positions;
  const roles = positions.filter((position) => position.short !== "GKP");
  const keeper = positions.find((position) => position.short === "GKP");
  const available = roles.map((position) => ({ ...position, min: value(position.id, "min"), max: value(position.id, "max") }));
  const sumMin = positions.reduce((sum, position) => sum + value(position.id, "min"), 0);
  const sumMax = positions.reduce((sum, position) => sum + value(position.id, "max"), 0);
  const constraint = sumMin > 11 ? "Minimums exceed the 11 starting places." : sumMax < 11 ? "Maximums do not allow 11 starting places." : available.some((position) => position.min > position.max) ? "A position minimum cannot exceed its maximum." : "";
  const formations = (() => {
    const result: number[][] = [];
    const target = 11 - (keeper?.min_play ?? 1);
    const visit = (index: number, current: number[]) => {
      if (index === roles.length) {
        if (current.reduce((total, count) => total + count, 0) === target) result.push(current);
        return;
      }
      const position = roles[index]!;
      for (let count = position.min_play; count <= position.max_play; count += 1) visit(index + 1, [...current, count]);
    };
    visit(0, []);
    return result;
  })();
  const exclusionReason = (formation: number[]) => {
    for (let index = 0; index < available.length; index += 1) {
      const position = available[index]!;
      const count = formation[index]!;
      if (count < position.min) return `${position.name} requires at least ${position.min} starters.`;
      if (count > position.max) return `${position.name} allows at most ${position.max} starters.`;
    }
    return "";
  };
  const setBound = (id: number, side: "min" | "max", nextValue: number) => {
    const position = positions.find((item) => item.id === id)!;
    const current = prefs.formation.find((item) => item.position === id) ?? { position: id, min: position.min_play, max: position.max_play };
    const next = { ...current, [side]: nextValue };
    if (next.min > next.max) return;
    const rest = prefs.formation.filter((item) => item.position !== id);
    const isDefault = next.min === position.min_play && next.max === position.max_play;
    onChange(isDefault ? rest : [...rest, next].sort((a, b) => a.position - b.position));
  };
  const formationLabel = (formation: number[]) => formation.join("-");
  const pitchRows = (formation: number[]) => [
    { short: "FWD", count: formation[roles.findIndex((position) => position.short === "FWD")] ?? 0 },
    { short: "MID", count: formation[roles.findIndex((position) => position.short === "MID")] ?? 0 },
    { short: "DEF", count: formation[roles.findIndex((position) => position.short === "DEF")] ?? 0 },
    { short: "GK", count: keeper?.min_play ?? 1 },
  ];

  return <section className="settings-card"><p className="eyebrow">PREFERENCES</p><h2>Formation</h2><p className="hint">Choose which starting formations remain available.</p>
    {positions.length === 0 ? <p className="hint">Positions appear after a Snapshot is fetched.</p> : <>
      <ul className="formation-grid" aria-label="Possible formations">
        {formations.map((formation) => {
          const label = formationLabel(formation);
          const reason = exclusionReason(formation);
          const reasonId = `formation-reason-${label}`;
          return <li key={label} className={`formation-tile${reason ? " excluded" : ""}`} tabIndex={reason ? 0 : undefined} aria-label={`${label}${reason ? `. Excluded: ${reason}` : ". Allowed"}`} aria-describedby={reason ? reasonId : undefined} title={reason || undefined}>
            <span className="formation-label">{label}</span>
            <div className="pitch-mini" aria-hidden="true">
              {pitchRows(formation).map((row) => <span className="pitch-row" key={row.short}><small>{row.short}</small><span className="pitch-players">{Array.from({ length: row.count }, (_, index) => <i key={index} />)}</span></span>)}
            </div>
            {reason && <span className="formation-reason" id={reasonId} role="tooltip">{reason}</span>}
          </li>;
        })}
      </ul>
      <p className="formation-summary" aria-live="polite">{constraint || `${formations.length - formations.filter((formation) => exclusionReason(formation)).length} formations allowed`}</p>
      <div className="position-bounds">{positions.map((position) => <fieldset key={position.id}><legend>{position.name}</legend>{(["min", "max"] as const).map((side) => <label key={side}>{side === "min" ? "Minimum" : "Maximum"}<span className="stepper"><button type="button" aria-label={`Decrease ${position.name} ${side}`} disabled={value(position.id, side) <= position.min_play || Boolean(constraint)} onClick={() => setBound(position.id, side, value(position.id, side) - 1)}>−</button><output>{value(position.id, side)}</output><button type="button" aria-label={`Increase ${position.name} ${side}`} disabled={value(position.id, side) >= position.max_play || Boolean(constraint)} onClick={() => setBound(position.id, side, value(position.id, side) + 1)}>+</button></span></label>)}</fieldset>)}</div>
    </>}
  </section>;
}

function Transfers({ prefs, onHorizon, onHit }: { prefs: Preferences; onHorizon: (value: number) => void; onHit: (value: Preferences["hit_policy"]) => void }) {
  return <section className="settings-card"><p className="eyebrow">PREFERENCES</p><h2>Transfers and hits</h2><label className="slider-label" htmlFor="horizon">Horizon <output>{prefs.horizon} Gameweeks</output></label><input id="horizon" type="range" min="1" max="10" step="1" value={prefs.horizon} onChange={(event) => onHorizon(Number(event.target.value))}/><p className="hint">How many upcoming Gameweeks the agent considers.</p><div className="transfer-fields"><Stepper label="Hit margin (points)" value={prefs.hit_policy.margin ?? 0} displayValue={prefs.hit_policy.margin ?? "Default"} min={0} max={20} step={0.5} onChange={(value) => onHit({ ...prefs.hit_policy, margin: value })}/><Stepper label="Max Hits per Gameweek" value={prefs.hit_policy.max_hits ?? 0} displayValue={prefs.hit_policy.max_hits ?? "Default"} min={0} max={5} step={1} onChange={(value) => onHit({ ...prefs.hit_policy, max_hits: value })}/></div><p className="hint">A Hit is proposed only when it gains this many points beyond its cost.</p></section>;
}
function Stepper({ label, value, displayValue = value, min, max, step, onChange }: { label: string; value: number; displayValue?: number | string; min: number; max: number; step: number; onChange: (value: number) => void }) { return <div className="stepper-control"><span>{label}</span><div className="stepper"><button type="button" aria-label={`Decrease ${label}`} disabled={value <= min} onClick={() => onChange(Math.max(min, value - step))}>−</button><output>{displayValue}</output><button type="button" aria-label={`Increase ${label}`} disabled={value >= max} onClick={() => onChange(Math.min(max, value + step))}>+</button></div></div>; }
