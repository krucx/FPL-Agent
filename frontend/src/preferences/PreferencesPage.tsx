import { useEffect, useMemo, useRef, useState } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import * as Dialog from "@radix-ui/react-dialog";
import { api } from "../api";
import { afterMutation, setQueryData, useQuery } from "../data/query";
import { usePageTiming } from "../pageTiming";
import { LoadError } from "../ui/LoadError";
import { ActionProgress, BusyButton } from "../ui/ActionProgress";
import { useServerAction } from "../ui/useServerAction";
import { useThemeSetting, type Theme } from "../theme";
import { Avatar, PlayerSearch } from "../players/PlayerSearch";
import type { Player } from "../players/search";
import type { Lesson, LessonListing } from "../retro/lessons";
import type { BetKind, Options, Preferences, Preset } from "./types";
import "./preferences.css";

type Status = "saved" | "error" | "saving" | null;
type Item = { id: string; label: string; section: string };
type AgentSettings = { reminder_minutes: number; backend_order: string[]; call_cap: number; retry_cap: number; lessons_enabled: boolean; projection_minutes_from_starts: boolean; projection_team_strength: boolean; projection_strength_blend_weight: number; theme: "light" | "dark" | "system"; dry_run: boolean; confirm_live_writes: boolean; transfers_write_verified: boolean; fpl_signed_in: boolean; last_successful_fetch: string | null };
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
const noPlayers: Player[] = [];
const noPresets: Preset[] = [];
const phrases = ["Prefer players with strong upcoming fixtures.", "Avoid Hits unless the long-term gain is clear.", "Prioritise secure starters."];

export function PreferencesPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const active = location.pathname.split("/").filter(Boolean).at(-1) ?? "strategy";
  const prefsQuery = useQuery<{ preferences: Preferences; presets: Preset[] }>("/preferences");
  const options = useQuery<Options>("/preferences/options").data ?? emptyOptions;
  // The players index is large and only Conviction bets use it: read it once they are opened.
  const [playersWanted, setPlayersWanted] = useState(active === "bets");
  if (active === "bets" && !playersWanted) setPlayersWanted(true);
  const playersQuery = useQuery<{ players: Player[] }>(playersWanted ? "/players" : null);
  const players = playersQuery.data?.players ?? noPlayers;
  const playersLoading = playersWanted && !playersQuery.data && !playersQuery.error;
  const presets = prefsQuery.data?.presets ?? noPresets;
  // The form edits a local copy. Newer server data replaces it only while nothing is unsaved.
  const [prefs, setPrefs] = useState<Preferences | null>(prefsQuery.data?.preferences ?? null);
  const latest = useRef<Preferences | null>(prefs);
  const synced = useRef<Preferences | null>(prefs);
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

  useEffect(() => {
    if (location.pathname === "/settings" || location.pathname === "/settings/") navigate("/settings/strategy", { replace: true });
    if (!items.some((item) => item.id === active)) navigate("/settings/strategy", { replace: true });
  }, [active, location.pathname, navigate]);
  const server = prefsQuery.data?.preferences;
  useEffect(() => {
    if (!server || server === synced.current) return;
    const unsaved = prefs !== null && JSON.stringify(prefs) !== JSON.stringify(synced.current);
    if (unsaved || status === "saving") return;
    synced.current = server; latest.current = server; setPrefs(server);
  }, [server, prefs, status]);
  const loadError = !prefs && prefsQuery.error ? `Could not load preferences: ${prefsQuery.error.message}` : "";
  const loadPreferences = () => { void prefsQuery.refresh().catch(() => undefined); };

  const persist = (next: Preferences, previous: Preferences) => {
    const id = ++sequence.current;
    latest.current = next;
    setPrefs(next);
    setStatus("saving"); setError(""); setUndoValue(previous);
    saveQueue.current = saveQueue.current.then(async () => {
      try {
        const result = await api<{ preferences: Preferences }>("/preferences", { method: "PUT", body: next });
        if (sequence.current === id) {
          synced.current = result.preferences; latest.current = result.preferences; setPrefs(result.preferences); setStatus("saved");
          // Preferences apply from the next Run, so their own answer is all that changes.
          setQueryData<{ preferences: Preferences; presets: Preset[] }>("/preferences", (current) => current && { ...current, preferences: result.preferences });
        }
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
  usePageTiming(items.some((item) => item.id === active) ? `settings.${active}` : null, prefs !== null);

  if (loadError) return <LoadError label="Settings could not be loaded" message={loadError} onRetry={loadPreferences} />;
  if (!prefs) return <p>Loading preferences…</p>;

  const body = () => {
    if (active === "strategy") return <Strategy prefs={prefs} presets={presets} help={presetHelp} setHelp={setPresetHelp} onText={(text) => setPrefs((current) => current ? { ...current, strategy: text } : current)} onTextBlur={() => commit({ strategy: prefs.strategy })} onPreset={(key) => commit({ presets: prefs.presets.includes(key) ? prefs.presets.filter((item) => item !== key) : [...prefs.presets, key] })} />;
    if (active === "bets") return <section className="settings-card"><div className="section-title"><div><p className="eyebrow">PREFERENCES</p><h2>Conviction bets</h2></div><Dialog.Root open={dialogOpen} onOpenChange={setDialogOpen}><Dialog.Trigger asChild><button className="button-primary" type="button">Add a player</button></Dialog.Trigger><Dialog.Portal><Dialog.Overlay className="dialog-overlay" /><Dialog.Content className="settings-dialog"><Dialog.Title>Add a Conviction bet</Dialog.Title><Dialog.Description>Choose a player and decide whether to Lock or Ban them.</Dialog.Description><PlayerSearch label="Player" players={players.filter((player) => !prefs.conviction_bets.some((bet) => bet.player_id === player.id))} selectedId={selectedPlayer?.id} onSelect={setSelectedPlayer} placeholder={players.length ? "Search players" : playersLoading ? "Loading players…" : "Fetch a Snapshot first"} /><div className="control-row"><label>Bet<select value={betKind} onChange={(event) => setBetKind(event.target.value as BetKind)}><option value="lock">Lock</option><option value="ban">Ban</option></select></label><label>Until Gameweek<select value={until} onChange={(event) => setUntil(event.target.value)}><option value="">No expiry</option>{Array.from({ length: Math.max(1, prefs.horizon + 1) }, (_, index) => (options.gameweek ?? 1) + index).map((gw) => <option key={gw} value={gw}>{gw}</option>)}</select></label></div><div className="dialog-actions"><Dialog.Close asChild><button className="button-secondary" type="button">Cancel</button></Dialog.Close><button type="button" className="button-primary" disabled={!selectedPlayer} onClick={() => { commit({ conviction_bets: [...prefs.conviction_bets, { player_id: selectedPlayer!.id, kind: betKind, until_gw: until ? Number(until) : null }] }); setSelectedPlayer(null); setUntil(""); setDialogOpen(false); }}>Add bet</button></div></Dialog.Content></Dialog.Portal></Dialog.Root></div><p className="hint">A Lock keeps a player in your squad; a Ban keeps them out. Changes apply from the next Run.</p><ul className="bet-list">{prefs.conviction_bets.map((bet) => { const player = playerById.get(bet.player_id); return <li key={bet.player_id}>{player && <Avatar player={player} size="small" />}<strong>{player?.web_name ?? `Player ${bet.player_id}`}</strong><div className="bet-controls"><button type="button" aria-pressed={bet.kind === "lock"} className={bet.kind === "lock" ? "selected" : ""} onClick={() => commit({ conviction_bets: prefs.conviction_bets.map((item) => item.player_id === bet.player_id ? { ...item, kind: "lock" } : item) })}>Lock</button><button type="button" aria-pressed={bet.kind === "ban"} className={bet.kind === "ban" ? "selected" : ""} onClick={() => commit({ conviction_bets: prefs.conviction_bets.map((item) => item.player_id === bet.player_id ? { ...item, kind: "ban" } : item) })}>Ban</button></div><label className="until-field">Until<select aria-label={`Until Gameweek for ${player?.web_name ?? bet.player_id}`} value={bet.until_gw ?? ""} onChange={(event) => commit({ conviction_bets: prefs.conviction_bets.map((item) => item.player_id === bet.player_id ? { ...item, until_gw: event.target.value ? Number(event.target.value) : null } : item) })}><option value="">No expiry</option>{Array.from({ length: Math.max(1, prefs.horizon + 1) }, (_, index) => (options.gameweek ?? 1) + index).map((gw) => <option key={gw} value={gw}>{gw}</option>)}</select></label><button className="remove-button" type="button" onClick={() => commit({ conviction_bets: prefs.conviction_bets.filter((item) => item.player_id !== bet.player_id) })}>Remove</button></li>; })}</ul></section>;
    if (active === "formation") return <Formation prefs={prefs} options={options} onChange={(formation) => commit({ formation })} />;
    if (active === "transfers") return <Transfers prefs={prefs} onHorizon={(horizon) => commit({ horizon })} onHit={(hit_policy) => commit({ hit_policy })} />;
    return <AgentSettingsSection active={active} />;
  };

  return <div className="settings-page"><header className="page-heading"><p className="eyebrow">SETTINGS</p><h1>Settings</h1><p>Shape how each recommendation Run fits your approach.</p><Link className="run-link" to="/?stage=data">Start a Run →</Link></header>
    <div className="settings-layout"><aside className="settings-nav" aria-label="Settings sections">{["Preferences", "Agent and app"].map((group) => <details key={group} open><summary>{group}</summary><nav aria-label={group}>{items.filter((item) => item.section === group).map((item) => <NavLink key={item.id} to={`/settings/${item.id}`} aria-current={active === item.id ? "page" : undefined}>{item.label}</NavLink>)}</nav></details>)}</aside>
      <main className="settings-content"><p className="applies-note">Each change applies from the next Run.</p>{error && <p className="inline-error" role="alert">Not saved: {error}. Your previous value is still in place.</p>}{body()}{active === "strategy" && <p className="strategy-footer">Preferences always take precedence over the strategy interpretation.</p>}</main>
    </div>{status === "saved" && <div className="save-toast" role="status"><span>Saved</span>{undoValue && <button type="button" onClick={undo}>Undo</button>}</div>}{status === "saving" && <p className="save-indicator" role="status">Saving…</p>}
  </div>;
}

function lessonSummary(lessons: Lesson[]): string {
  if (!lessons.length) return "No club trend is strong enough for a Lesson now.";
  const used = lessons.filter((x) => x.enabled);
  const favour = used.filter((x) => x.factor > 0).length;
  const ignored = lessons.length - used.length;
  return `${lessons.length} current ${lessons.length === 1 ? "Lesson" : "Lessons"}: ${favour} to favour, ${used.length - favour} to avoid${ignored ? `, ${ignored} you ignored` : ""}.`;
}

function AgentSettingsSection({ active }: { active: string }) {
  const lessonList = useQuery<LessonListing>(active === "ai" ? "/retrospectives" : null);
  const { theme, setTheme } = useThemeSetting();
  const query = useQuery<AgentSettings>("/settings");
  const settings = query.data ?? null;
  const setSettings = (value: AgentSettings) => setQueryData("/settings", value);
  const [saveError, setError] = useState("");
  const error = saveError || (!settings && query.error ? query.error.message : "");
  const [confirmDryRun, setConfirmDryRun] = useState(false);
  const [undo, setUndo] = useState<AgentSettings | null>(null);
  // The number fields save on blur; newer server values replace them unless being edited.
  const [callCapDraft, setCallCapDraft] = useState(String(settings?.call_cap ?? 12));
  const [retryCapDraft, setRetryCapDraft] = useState(String(settings?.retry_cap ?? 3));
  const shown = useRef(settings);
  useEffect(() => {
    if (!settings) return;
    const before = shown.current;
    shown.current = settings;
    setCallCapDraft((draft) => (!before || draft === String(before.call_cap) ? String(settings.call_cap) : draft));
    setRetryCapDraft((draft) => (!before || draft === String(before.retry_cap) ? String(settings.retry_cap) : draft));
  }, [settings]);
  const load = () => { setError(""); void query.refresh().catch(() => undefined); };
  const save = async (patch: Partial<AgentSettings>) => {
    if (!settings) return;
    const previous = settings;
    const next = { ...settings, ...patch };
    setSettings(next); setError(""); setUndo(previous);
    if (patch.theme && Object.keys(patch).length === 1) { setTheme(patch.theme); return; }
    if (patch.theme && patch.theme !== settings.theme) setTheme(patch.theme);
    try {
      const saved = await api<AgentSettings>("/settings", { method: "PUT", body: next });
      setSettings(saved); setCallCapDraft(String(saved.call_cap)); setRetryCapDraft(String(saved.retry_cap));
      void afterMutation("settings");
    }
    catch (e) { setSettings(previous); setError((e as Error).message); }
  };
  if (!settings) return <section className="settings-card"><h2>{active === "reminders" ? "Reminders and automation" : active === "ai" ? "AI and Lessons" : "Appearance and connection"}</h2>{error ? <LoadError label="Settings could not be loaded" message={error} onRetry={load} /> : <p role="status">Loading settings…</p>}</section>;
  const switchField = (label: string, checked: boolean, onChange: (value: boolean) => void, disabled = false) => <label className="agent-setting-switch"><span>{label}</span><input type="checkbox" role="switch" aria-label={label} checked={checked} disabled={disabled} onChange={(event) => onChange(event.target.checked)} /><span className="switch-track" aria-hidden="true"><span /></span></label>;
  return <section className="settings-card" aria-labelledby="agent-settings-title">
    <p className="eyebrow">AGENT AND APP</p><h2 id="agent-settings-title">{active === "reminders" ? "Reminders and automation" : active === "ai" ? "AI and Lessons" : "Appearance and connection"}</h2>
    {active === "reminders" && <>
      <label className="agent-setting-field">Approval reminder timing <select aria-label="Approval reminder timing" value={settings.reminder_minutes} onChange={(e) => void save({ reminder_minutes: Number(e.target.value) })}><option value={30}>30 minutes</option><option value={60}>1 hour</option><option value={120}>2 hours (default)</option><option value={240}>4 hours</option><option value={360}>6 hours</option><option value={720}>12 hours</option><option value={1440}>24 hours</option></select></label>
      <p className="hint">The main Run remains at 24 hours before the Deadline; the Plan re-check stays at 3 hours.</p>
    </>}
    {active === "ai" && <>
      <LlmStatus />
      <label className="agent-setting-field">Backend order <select aria-label="Backend order" value={settings.backend_order.join(",")} onChange={(e) => void save({ backend_order: e.target.value.split(",") })}><option value="claude,codex">Claude Code, then Codex</option><option value="codex,claude">Codex, then Claude Code</option></select></label>
      <label className="agent-setting-field">LLM calls per Run <input type="number" aria-label="LLM calls per Run" min={1} max={50} value={callCapDraft} onChange={(e) => setCallCapDraft(e.target.value)} onBlur={() => { const value = Number(callCapDraft); if (Number.isInteger(value) && value >= 1 && value <= 50) void save({ call_cap: value }); else setCallCapDraft(String(settings.call_cap)); }} /></label>
      <label className="agent-setting-field">Retry cap <input type="number" aria-label="Retry cap" min={0} max={10} value={retryCapDraft} onChange={(e) => setRetryCapDraft(e.target.value)} onBlur={() => { const value = Number(retryCapDraft); if (Number.isInteger(value) && value >= 0 && value <= 10) void save({ retry_cap: value }); else setRetryCapDraft(String(settings.retry_cap)); }} /></label>
      <div className="lesson-setting" role="group" aria-labelledby="lesson-setting-title">
        <div><strong id="lesson-setting-title">Lessons</strong><p role="status">{settings.lessons_enabled ? "Used in your projections" : "Ignored: no Lesson is being used"}</p></div>
        <button type="button" className="button-secondary" onClick={() => void save({ lessons_enabled: !settings.lessons_enabled })}>{settings.lessons_enabled ? "Ignore all Lessons" : "Use Lessons"}</button>
      </div>
      <p className="hint">This changes projections from the next Run, not a Plan already made.</p>
      {lessonList.error && !lessonList.data ? <LoadError label="Lessons could not be loaded" message={lessonList.error.message} onRetry={() => void lessonList.refresh().catch(() => undefined)} />
        : lessonList.data && <p className="hint">{lessonSummary(lessonList.data.lessons)} {lessonList.data.lessons.length > 0 && <Link className="underline" to={`/?gw=${lessonList.data.lessons_gameweek}&stage=retrospective`}>See the Lessons</Link>}</p>}
      {switchField("Use starts and substitute minutes", settings.projection_minutes_from_starts, (v) => void save({ projection_minutes_from_starts: v }))}<p className="hint">Estimates start and substitute appearances separately from recent Snapshot match history.</p>
      {switchField("Use club strength in fixture projections", settings.projection_team_strength, (v) => void save({ projection_team_strength: v }))}<p className="hint">Blends FPL attack and defence ratings with fixture difficulty for each fixture.</p>
      {settings.projection_team_strength && <label className="agent-setting-field">Club strength blend <input type="number" aria-label="Club strength blend" min={0} max={1} step={0.1} value={settings.projection_strength_blend_weight} onChange={(e) => { const value = Number(e.target.value); if (value >= 0 && value <= 1) void save({ projection_strength_blend_weight: value }); }} /></label>}
    </>}
    {active === "appearance" && <>
      <label className="agent-setting-field">Theme <select aria-label="Theme preference" value={theme} onChange={(e) => void save({ theme: e.target.value as Theme })}><option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option></select></label>
      {switchField("Dry-run mode", settings.dry_run, (v) => v ? void save({ dry_run: true }) : setConfirmDryRun(true))}<p className="hint">When dry-run is on, no FPL changes are sent.</p>
      <div className="agent-status"><strong>FPL connection</strong><span>{settings.fpl_signed_in ? "Signed in" : "Not signed in"}</span><span>Last successful fetch: {settings.last_successful_fetch ? new Date(settings.last_successful_fetch).toLocaleString() : "Not available"}</span></div>
      <div className="agent-status"><strong>Transfers write verified</strong><span>{settings.transfers_write_verified ? "Verified" : "Not verified"}</span><span className="hint">Read-only record of an owner-approved transfer read back identically.</span></div>
    </>}
    {error && <p className="inline-error" role="alert">Not saved: {error}</p>}{undo && <div className="save-toast" role="status"><span>Saved</span><button type="button" onClick={() => { void save(undo); setUndo(null); }}>Undo</button></div>}
    <Dialog.Root open={confirmDryRun} onOpenChange={setConfirmDryRun}><Dialog.Portal><Dialog.Overlay className="dialog-overlay"/><Dialog.Content className="settings-dialog"><Dialog.Title>Allow real FPL writes?</Dialog.Title><Dialog.Description>Turning off dry-run means the agent will be able to write changes to your real FPL team after you approve a Plan.</Dialog.Description><div className="dialog-actions"><Dialog.Close asChild><button type="button" className="button-secondary">Cancel</button></Dialog.Close><button type="button" className="button-primary" onClick={() => { setConfirmDryRun(false); void save({ dry_run: false, confirm_live_writes: true }); }}>Turn off dry-run</button></div></Dialog.Content></Dialog.Portal></Dialog.Root>
  </section>;
}

const providerStatusLabel = {
  available: "Available",
  cli_missing: "CLI missing",
  not_logged_in: "Sign-in required",
  token_expired: "Sign-in expired",
  usage_limit: "Usage limit reached",
  timed_out: "Timed out",
  unavailable: "Check failed",
};

type SubscriptionStatus = Record<"claude" | "codex", keyof typeof providerStatusLabel>;

function LlmStatus() {
  const [statuses, setStatuses] = useState<SubscriptionStatus | null>(null);
  // Each subscription gets up to 45 seconds to answer; the backend reports each one as it does.
  const checking = useServerAction("llm-check", {
    title: "Checking subscriptions",
    firstStep: "Asking Claude Code and Codex for a one-word reply…",
  });

  async function check() {
    setStatuses(null);
    try {
      setStatuses(await checking.run(() => api<SubscriptionStatus>("/settings/llm-status", { method: "POST" }), {
        success: "Checked.",
        failure: () => "Could not check the subscriptions. Try again.",
      }));
    } catch { /* shown in the progress */ }
  }

  return <div className="agent-status">
    <strong>LLM subscriptions</strong>
    <div aria-live="polite">
      {statuses && <>
        <div>Claude Code · {providerStatusLabel[statuses.claude]}</div>
        <div>Codex · {providerStatusLabel[statuses.codex]}</div>
        {Object.values(statuses).some((s) => s === "not_logged_in" || s === "token_expired") &&
          <p className="hint">Run <code>make llm-login</code> to set up or renew sign-in.</p>}
      </>}
    </div>
    {checking.view && checking.view.status !== "succeeded" && <ActionProgress {...checking.view} completedNoun="step" />}
    <BusyButton className="button-secondary" busy={checking.busy} busyLabel="Checking subscriptions…" onClick={() => void check()}>
      Check subscriptions
    </BusyButton>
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
