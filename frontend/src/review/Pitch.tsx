import { useEffect, useRef, useState } from "react";
import type { CurrentTeam, Player, Plan } from "./types";
import { availability, money, pts } from "./format";
import { Avatar } from "../players/PlayerSearch";
import type { Player as SearchPlayer } from "../players/search";
import { clubAccents } from "../ui/clubs";
import { PlayerSearch } from "../players/PlayerSearch";
import { lineupEdit, replacementEdit, type EditBody } from "./PlanEditActions";

function Card({ p, captain, vice, players, benchOrder, change, editable, plan, onEdit, onReplaceRequest }: { p: Player; captain: boolean; vice: boolean; players: SearchPlayer[]; benchOrder?: string; change?: string[]; editable?: boolean; plan?: Plan; onEdit?: (body: EditBody) => void; onReplaceRequest?: (player: Player) => void }) {
  const [open, setOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const outside = (event: PointerEvent) => { if (!event.composedPath().includes(menuRef.current as EventTarget)) setOpen(false); };
    const escape = (event: KeyboardEvent) => { if (event.key === "Escape") setOpen(false); };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => { document.removeEventListener("pointerdown", outside); document.removeEventListener("keydown", escape); };
  }, [open]);
  const flag = availability(p);
  const indexed = players.find((player) => player.id === p.id);
  const visual: SearchPlayer = indexed ?? {
    id: p.id, web_name: p.name, full_name: p.name, club_name: p.club, club_code: p.club,
    position: p.position === "GK" ? "Goalkeeper" : p.position === "DEF" ? "Defender" : p.position === "MID" ? "Midfielder" : "Forward",
    price: p.price / 10, availability: p.status === "a" ? "Available" : p.news || "Unavailable", photo_url: null, badge_url: null,
    projected_points: p.projected_points,
  };
  const labelClass = (label: string) => label === "In" ? "label-in" : label === "Out" ? "label-out" : "";
  return (
    <li className={`card${flag ? " flagged" : ""}${change?.length ? " changed" : ""}`} data-testid={`player-${p.id}`} tabIndex={editable ? 0 : undefined} style={{ "--club-accent": (clubAccents as Record<string, string>)[p.club] ?? "var(--border)" } as React.CSSProperties} onContextMenu={editable ? (event) => { event.preventDefault(); setOpen(true); } : undefined} onKeyDown={editable ? (event) => { if (event.key === "ContextMenu" || (event.shiftKey && event.key === "F10")) { event.preventDefault(); setOpen(true); } } : undefined}>
      {benchOrder && <span className="bench-order">{benchOrder}</span>}
      {editable ? <div className="card-details"><span className="player-title"><Avatar player={visual} size="small" initialsCount={1} /><strong>{visual.web_name}</strong></span>{flag && <span className="flag" title={p.news}>{flag}</span>}</div> : <details className="card-details">
        <summary className="player-title"><Avatar player={visual} size="small" initialsCount={1} /><strong>{visual.web_name}</strong></summary>
        <span className="card-extra"><span>{visual.full_name} · {p.club} · {money(p.price)}</span>{flag && <span className="flag" title={p.news}>{flag}{p.news ? ` · ${p.news}` : ""}</span>}</span>
      </details>}
      <span className="card-key-info">{pts(p.projected_points)} pts</span>
      <span className="card-labels">
        {captain && <abbr className="role-label label-captain" title="Captain">C</abbr>}
        {vice && <abbr className="role-label label-vice" title="Vice-captain">V</abbr>}
        {change?.map((label) => <span className={`change-label ${labelClass(label)}`} key={label}>{label}</span>)}
      </span>
      {editable && plan && onEdit && <div className="card-menu" ref={menuRef} onPointerDownCapture={(event) => event.stopPropagation()}>
        <button type="button" className="card-menu-trigger" aria-label={`Actions for ${p.name}`} aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)}>•••</button>
        {open && <div className="card-menu-panel" aria-label={`${p.name} actions`}>
          <div role="menu" aria-label={`${p.name} actions`} onKeyDown={(event) => { if (event.key === "Escape") { event.preventDefault(); setOpen(false); } }}>
          {!benchOrder && <><button role="menuitem" type="button" disabled={p.id === plan.captain.id} aria-label={p.id === plan.captain.id ? "Make captain (already captain)" : undefined} title={p.id === plan.captain.id ? "Already captain" : undefined} onClick={() => { onEdit({ captain: p.id }); setOpen(false); }}>Make captain</button><button role="menuitem" type="button" disabled={p.id === plan.vice_captain.id || p.id === plan.captain.id} aria-label={p.id === plan.captain.id ? "Make vice-captain (captain cannot also be vice-captain)" : p.id === plan.vice_captain.id ? "Make vice-captain (already vice-captain)" : undefined} title={p.id === plan.captain.id ? "Captain cannot also be vice-captain" : p.id === plan.vice_captain.id ? "Already vice-captain" : undefined} onClick={() => { onEdit({ vice_captain: p.id }); setOpen(false); }}>Make vice-captain</button></>}
          {benchOrder ? plan.xi.filter((player) => player.position === p.position).map((player) => <button role="menuitem" type="button" key={player.id} onClick={() => { onEdit(lineupEdit(player, p)); setOpen(false); }}>Start in place of {player.name}</button>) : plan.bench.filter((player) => player.position === p.position).map((player) => <button role="menuitem" type="button" key={player.id} onClick={() => { onEdit(lineupEdit(p, player)); setOpen(false); }}>Swap with {player.name}</button>)}
          <button role="menuitem" type="button" onClick={() => { onReplaceRequest?.(p); setOpen(false); }}>Swap with bench</button>
          </div>
        </div>}
      </div>}
    </li>
  );
}

export function Pitch({
  xi,
  bench,
  captain,
  vice,
  label,
  players = [],
  changes,
  editable = false,
  plan,
  onEdit,
}: {
  xi: Player[];
  bench: Player[];
  captain: number | null;
  vice: number | null;
  label: string;
  players?: SearchPlayer[];
  changes?: Map<number, string[]>;
  editable?: boolean;
  plan?: Plan;
  onEdit?: (body: EditBody) => void;
}) {
  const rows = (["GK", "DEF", "MID", "FWD"] as const).map((pos) => xi.filter((p) => p.position === pos));
  const [replacePlayer, setReplacePlayer] = useState<Player | null>(null);
  const [pickOutgoing, setPickOutgoing] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const originalOutgoing = replacePlayer && plan ? plan.transfers.find(({ in: incoming }) => incoming.id === replacePlayer.id)?.out : undefined;
  const currentMembers = plan ? [...plan.xi, ...plan.bench] : [];
  const replacementBudget = replacePlayer && plan ? (plan.bank_after + replacePlayer.price) / 10 : 0;
  const replacementPosition = replacePlayer?.position === "GK" ? "Goalkeeper" : replacePlayer?.position === "DEF" ? "Defender" : replacePlayer?.position === "MID" ? "Midfielder" : replacePlayer?.position === "FWD" ? "Forward" : undefined;
  const replacementCandidates = players.filter((candidate) => candidate.position === replacementPosition && (!currentMembers.some((member) => member.id === candidate.id) || candidate.id === originalOutgoing?.id));
  const selectReplacement = (candidate: SearchPlayer) => {
    if (!replacePlayer || !plan || !onEdit) return;
    const incoming = [...plan.xi, ...plan.bench, ...plan.transfers.map(({ out }) => out)].find((member) => member.id === candidate.id) ?? {
      ...replacePlayer, id: candidate.id, name: candidate.web_name, club: candidate.club_name,
      price: Math.round(candidate.price * 10), status: "a" as const, chance: null, news: "",
      projected_points: candidate.projected_points ?? 0, horizon_points: 0,
    };
    if (candidate.id !== replacePlayer.id) onEdit(replacementEdit(replacePlayer, incoming));
    setReplacePlayer(null);
    setPickOutgoing(false);
    setSearchOpen(false);
  };
  return (
    <section aria-label={label} className="pitch-wrap">
      <div className="pitch">
        {rows.map((row, i) => <div className="pitch-row" key={i}>
          <span className="position-label">{(["GK", "DEF", "MID", "FWD"] as const)[i]}</span>
          <ul className="line" aria-label={({ GK: "Goalkeeper row", DEF: "Defender row", MID: "Midfielder row", FWD: "Forward row" } as const)[(["GK", "DEF", "MID", "FWD"] as const)[i]]}>
            {row.map((p) => <Card key={p.id} p={p} captain={p.id === captain} vice={p.id === vice} players={players} change={changes?.get(p.id)} editable={editable} plan={plan} onEdit={onEdit} onReplaceRequest={(member) => { setReplacePlayer(member); setPickOutgoing(false); setSearchOpen(false); }} />)}
          </ul>
        </div>)}
      </div>
      <ul className="bench" aria-label="Bench">
        {bench.map((p, i) => <Card key={p.id} p={p} captain={p.id === captain} vice={p.id === vice} players={players} benchOrder={i === 0 ? "Bench GK" : `Bench ${i}`} editable={editable} plan={plan} onEdit={onEdit} onReplaceRequest={(member) => { setReplacePlayer(member); setPickOutgoing(false); setSearchOpen(false); }} />)}
        {editable && plan && onEdit && <li className="card add-player-slot">
          {replacePlayer ? <>
            <strong>{`Replace ${replacePlayer.name}`}</strong>
            {!searchOpen ? <button type="button" aria-label="Add player to bench" onClick={() => setSearchOpen(true)}>Add player</button> : <PlayerSearch label={`Replace ${replacePlayer.name} with`} players={replacementCandidates} selectedId={originalOutgoing?.id} disabled={(candidate) => candidate.price > replacementBudget} reason={(candidate) => candidate.price > replacementBudget ? `£${(candidate.price - replacementBudget).toFixed(1)}m over your bank` : undefined} onSelect={selectReplacement} />}
          </> : <button type="button" aria-label="Add player to bench" onClick={() => setPickOutgoing(true)}>Add player</button>}
          {!replacePlayer && pickOutgoing && <div className="replace-outgoing" role="group" aria-label="Choose player to replace">{currentMembers.map((member) => <button type="button" key={member.id} onClick={() => { setReplacePlayer(member); setPickOutgoing(false); setSearchOpen(true); }}>{member.name}</button>)}</div>}
        </li>}
      </ul>
    </section>
  );
}

export function CurrentTeamView({ team, players = [] }: { team: CurrentTeam; players?: SearchPlayer[] }) {
  return (
    <>
      <p className="muted">
        Bank {money(team.bank)} · {team.free_transfers} free transfer
        {team.free_transfers === 1 ? "" : "s"}
      </p>
      <Pitch
        label="Current team"
        xi={team.xi}
        bench={team.bench}
        captain={team.captain}
        vice={team.vice_captain}
        players={players}
      />
    </>
  );
}
