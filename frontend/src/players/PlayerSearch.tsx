import { useEffect, useId, useMemo, useRef, useState } from "react";
import { clubAccents } from "../ui/clubs";
import { rankPlayers, searchChips, type Player } from "./search";
import "./players.css";

export function Avatar({ player, size = "normal", initialsCount = 2 }: { player: Player; size?: "normal" | "small"; initialsCount?: 1 | 2 }) {
  const initials = (player.full_name || player.web_name).split(/[ -]/).map((x) => x[0]).join("").slice(0, initialsCount).toUpperCase();
  const accent = (clubAccents as Record<string, string>)[player.club_code] ?? "var(--border)";
  return <span className={`player-avatar ${size}`} style={{ "--club-accent": accent } as React.CSSProperties}>
    {player.photo_url && <img src={player.photo_url} alt="" loading="lazy" decoding="async" onError={(event) => { event.currentTarget.hidden = true; }} />}
    <span aria-hidden="true">{initials || "?"}</span>
    {player.badge_url && <img className="player-badge" src={player.badge_url} alt="" loading="lazy" decoding="async" onError={(event) => { event.currentTarget.hidden = true; }} />}
  </span>;
}

export function PlayerRow({ player }: { player: Player }) {
  return <span className="player-row"><Avatar player={player} size="small" /><span className="player-main"><strong>{player.web_name}</strong><small>{player.club_name} · {player.position}</small></span><span className="player-meta"><span>£{player.price.toFixed(1)}m</span><span className={`availability ${player.availability === "Available" ? "available" : "unavailable"}`}>{player.availability}</span></span></span>;
}

type Props = { label: string; players: Player[]; onSelect: (player: Player) => void; selectedId?: number | null; allow?: (player: Player) => boolean; disabled?: (player: Player) => boolean; reason?: (player: Player) => string | undefined; placeholder?: string; mineIds?: number[] };
export function PlayerSearch({ label, players, onSelect, selectedId, allow = () => true, disabled = () => false, reason, placeholder = "Search players", mineIds }: Props) {
  const [query, setQuery] = useState(""); const [open, setOpen] = useState(false); const [active, setActive] = useState(-1);
  const [position, setPosition] = useState(""); const [club, setClub] = useState(""); const [maxPrice, setMaxPrice] = useState(""); const [availability, setAvailability] = useState(""); const [mineOnly, setMineOnly] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null); const inputRef = useRef<HTMLInputElement>(null);
  const refocusingAfterClose = useRef(false);
  const focusInputAfterClose = () => {
    if (document.activeElement !== inputRef.current) refocusingAfterClose.current = true;
    inputRef.current?.focus();
  };
  const id = useId(); const listId = `${id}-list`;
  useEffect(() => {
    const closeOnOutsidePointer = (event: PointerEvent) => {
      if (event.target instanceof Node && !rootRef.current?.contains(event.target)) setOpen(false);
    };
    document.addEventListener("pointerdown", closeOnOutsidePointer);
    return () => document.removeEventListener("pointerdown", closeOnOutsidePointer);
  }, []);
  const clubs = useMemo(() => [...new Set(players.map((player) => player.club_code))].sort(), [players]);
  const results = useMemo(() => rankPlayers(players.filter((player) => allow(player) && (!mineOnly || mineIds?.includes(player.id)) && (!position || player.position === position) && (!club || player.club_code === club) && (!maxPrice || player.price <= Number(maxPrice)) && (!availability || (availability === "Available" ? player.availability === availability : player.availability !== "Available"))), query).slice(0, 30), [allow, availability, club, maxPrice, mineIds, mineOnly, players, position, query]);
  const choose = (player: Player) => { onSelect(player); setQuery(player.web_name); setOpen(false); };
  return <div className="player-search" ref={rootRef} onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOpen(false); }} onKeyDown={(event) => { if (event.key === "Escape" && open) { event.preventDefault(); setOpen(false); focusInputAfterClose(); } }}>
    <label htmlFor={id}>{label}</label>
    <input ref={inputRef} id={id} role="combobox" aria-autocomplete="list" aria-expanded={open} aria-controls={open ? listId : undefined} aria-activedescendant={open && active >= 0 && results[active] ? `${listId}-${results[active].id}` : undefined} value={query} placeholder={placeholder} onFocus={() => { if (refocusingAfterClose.current) refocusingAfterClose.current = false; else setOpen(true); }} onChange={(e) => { setQuery(e.target.value); setOpen(true); setActive(-1); }} onKeyDown={(e) => {
      if (e.key === "ArrowDown") { e.preventDefault(); setOpen(true); setActive((x) => Math.min(x + 1, results.length - 1)); }
      if (e.key === "ArrowUp") { e.preventDefault(); setActive((x) => Math.max(0, x < 0 ? results.length - 1 : x - 1)); }
      if (e.key === "Enter" && open && active >= 0 && results[active]) { e.preventDefault(); if (!disabled(results[active]!)) choose(results[active]!); }
    }} />
    {open && <div className="player-popover">
      <div className="player-popover-header"><strong>Search players</strong><button className="player-search-close" type="button" aria-label="Close search" title="Close search" onClick={() => { setOpen(false); focusInputAfterClose(); }}><svg aria-hidden="true" focusable="false" viewBox="0 0 20 20"><path d="m5 5 10 10M15 5 5 15" /></svg></button></div>
      <div className="player-filters">
      <label>Position<select aria-label="Filter by position" value={position} onChange={(e) => setPosition(e.target.value)}><option value="">Any</option>{["Goalkeeper", "Defender", "Midfielder", "Forward"].map((value) => <option key={value}>{value}</option>)}</select></label>
      <label>Club<select aria-label="Filter by club" value={club} onChange={(e) => setClub(e.target.value)}><option value="">Any</option>{clubs.map((value) => <option key={value}>{value}</option>)}</select></label>
      <label>Max price<input aria-label="Max price" inputMode="decimal" type="number" min="0" step="0.1" value={maxPrice} onChange={(e) => setMaxPrice(e.target.value)} /></label>
      <label>Availability<select aria-label="Filter by availability" value={availability} onChange={(e) => setAvailability(e.target.value)}><option value="">Any</option><option>Available</option><option>Unavailable</option></select></label>
      {mineIds && <label className="mine-filter"><input type="checkbox" checked={mineOnly} onChange={(e) => setMineOnly(e.target.checked)} />Mine</label>}
    </div><div className="player-chips" aria-live="polite">{searchChips(query, players).map((chip) => <span className="filter-chip" key={chip}>{chip}</span>)}{position && <span className="filter-chip">Position: {position}</span>}{club && <span className="filter-chip">Club: {club}</span>}{maxPrice && <span className="filter-chip">Max price: £{maxPrice}m</span>}{availability && <span className="filter-chip">Availability: {availability}</span>}{mineOnly && <span className="filter-chip">Mine</span>}</div>
      <ul id={listId} role="listbox" aria-label={`${label} results`}>
        {results.length ? results.map((player, index) => <li id={`${listId}-${player.id}`} role="option" aria-disabled={disabled(player)} aria-selected={player.id === selectedId} key={player.id} className={`${active === index ? "active" : ""} ${disabled(player) ? "disabled" : ""}`} onMouseDown={(event) => event.preventDefault()} onMouseEnter={() => setActive(index)} onClick={() => !disabled(player) && choose(player)}><PlayerRow player={player} />{reason?.(player) && <small className="player-reason">{reason(player)}</small>}</li>) : <li role="option" aria-disabled="true" aria-selected="false" className="no-results">No matching players</li>}
      </ul>
      <p className="player-results-count" aria-live="polite">{results.length} {results.length === 1 ? "player" : "players"} available</p>
    </div>}
  </div>;
}
