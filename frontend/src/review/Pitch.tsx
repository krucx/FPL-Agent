import { useId, useRef, useState, type ReactNode } from "react";
import type { CurrentTeam, Player, Plan } from "./types";
import { availability, money, pts } from "./format";
import { Avatar } from "../players/PlayerSearch";
import type { Player as SearchPlayer } from "../players/search";
import { clubAccents } from "../ui/clubs";
import { PlayerSearch } from "../players/PlayerSearch";
import { benchReorderEdit, captainDropDecision, lineupEdit, lineupSwapDecision, replacementEdit, type DropDecision, type EditBody } from "./PlanEditActions";

type DragSource = { kind: "player"; player: Player } | { kind: "captain" | "vice_captain"; player: Player };

function Card({ p, captain, vice, players, benchOrder, change, editable, instructionsId, dragSource, dropDecision, onPickUp, onDrop, onActivate, onDragHover, onTargetFocus, onCancel, onDragEnd, onMoveTarget }: {
  p: Player; captain: boolean; vice: boolean; players: SearchPlayer[]; benchOrder?: string; change?: string[]; editable?: boolean;
  instructionsId?: string;
  dragSource?: DragSource | null; dropDecision?: DropDecision | null;
  onPickUp?: (source: DragSource) => void; onDrop?: (target: Player) => void; onActivate?: (target: Player) => void; onDragHover?: (target: Player) => void;
  onTargetFocus?: (target: Player) => void; onCancel?: () => void; onDragEnd?: () => void; onMoveTarget?: (direction: -1 | 1) => void;
}) {
  const flag = availability(p);
  const warningName = flag?.replace(/\s+(\d+)%$/, ", $1% chance of playing") ?? "";
  const warningClass = p.status === "d" ? "warning-doubtful" : ["i", "s", "u"].includes(p.status) ? "warning-severe" : "warning-neutral";
  const indexed = players.find((player) => player.id === p.id);
  const visual: SearchPlayer = indexed ?? {
    id: p.id, web_name: p.name, full_name: p.name, club_name: p.club, club_code: p.club,
    position: p.position === "GK" ? "Goalkeeper" : p.position === "DEF" ? "Defender" : p.position === "MID" ? "Midfielder" : "Forward",
    price: p.price / 10, availability: p.status === "a" ? "Available" : p.news || "Unavailable", photo_url: null, badge_url: null,
    projected_points: p.projected_points,
  };
  const changeMarker = change?.includes("From bench")
    ? { label: "From bench", glyph: "↑", className: "label-vice" }
    : change?.includes("Out")
      ? { label: "Out", glyph: "←", className: "label-out" }
      : change?.includes("In")
        ? { label: "In", glyph: "→", className: "label-in" }
        : null;
  const isXi = !benchOrder;
  const sourceId = dragSource?.player.id;
  const isSource = dragSource?.kind === "player" && sourceId === p.id;
  const dropClass = dropDecision ? (dropDecision.legal ? "legal-drop" : "illegal-drop") : "";
  const pickupRole = (kind: "captain" | "vice_captain") => {
    onPickUp?.({ kind, player: p });
  };
  const onCardKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (!editable) return;
    if (event.key === "Escape" && dragSource) { event.preventDefault(); onCancel?.(); return; }
    if (dragSource && ["ArrowRight", "ArrowDown"].includes(event.key)) { event.preventDefault(); onMoveTarget?.(1); return; }
    if (dragSource && ["ArrowLeft", "ArrowUp"].includes(event.key)) { event.preventDefault(); onMoveTarget?.(-1); return; }
    if (event.key === " " || event.key === "Enter") { event.preventDefault(); onActivate?.(p); }
  };
  return (
    <li className={`card${flag ? " flagged" : ""}${change?.length ? " changed" : ""}${isSource ? " drag-source" : ""}${dropClass ? ` ${dropClass}` : ""}`}
      data-testid={`player-${p.id}`} data-player-position={p.position} draggable={editable}
      style={{ "--club-accent": (clubAccents as Record<string, string>)[p.club] ?? "var(--border)" } as React.CSSProperties}
      onClick={editable ? (event) => { if (!(event.target as HTMLElement).closest(".card-corner-icon")) onActivate?.(p); } : undefined}
      onDragStart={editable ? (event) => { event.dataTransfer.effectAllowed = "move"; event.dataTransfer.setData("text/plain", String(p.id)); onPickUp?.({ kind: "player", player: p }); } : undefined}
      onDragEnd={editable ? onDragEnd : undefined} onDragOver={editable ? (event) => { event.preventDefault(); onDragHover?.(p); } : undefined}
      onDrop={editable ? (event) => { event.preventDefault(); onDrop?.(p); } : undefined}>
      <div className="card-action" role={editable ? "button" : undefined} aria-description={editable ? `${benchOrder ? `${benchOrder}. ` : "Starting XI. "}${visual.position} for ${visual.club_name}. Press Space to pick up, use an arrow key to choose a target, then press Space to drop. Press Escape to cancel.` : undefined} aria-describedby={editable ? instructionsId : undefined}
        data-edit-target={editable ? "true" : undefined} data-player-position={p.position} aria-grabbed={isSource || undefined}
        tabIndex={editable ? 0 : undefined} title={dropDecision && !dropDecision.legal ? dropDecision.reason : undefined}
        onKeyDown={onCardKeyDown} onFocus={editable ? () => onTargetFocus?.(p) : undefined}>
      <div className="card-details" title={`${visual.full_name} · ${p.club} · ${money(p.price)}${p.news ? ` · ${p.news}` : ""}`}>
        <span className="player-title"><Avatar player={visual} size="small" initialsCount={1} /><strong>{visual.web_name}</strong></span>
      </div>
      <span className="card-key-info">{pts(p.projected_points)} pts</span>
      </div>
      <span className="card-highlights">
        {benchOrder && <span className="bench-order" title={benchOrder} aria-label={benchOrder}>{benchOrder.replace("Bench ", "")}</span>}
        {changeMarker && <span className={`change-label change-marker card-corner-icon ${changeMarker.className}`} title={changeMarker.label} aria-label={changeMarker.label} role="img">{changeMarker.glyph}</span>}
        {editable ? <>
          {captain && <button type="button" title="Captain" draggable className="role-label card-corner-icon label-captain role-drag-source" aria-label="Pick up captain badge" onClick={(event) => { event.stopPropagation(); pickupRole("captain"); }} onDragStart={(event) => { event.stopPropagation(); event.dataTransfer.effectAllowed = "move"; event.dataTransfer.setData("text/plain", "captain"); pickupRole("captain"); }} onDragEnd={onDragEnd} onKeyDown={(event) => { if (event.key === " " || event.key === "Enter") { event.preventDefault(); event.stopPropagation(); pickupRole("captain"); } }}>C</button>}
          {vice && <button type="button" title="Vice-captain" draggable className="role-label card-corner-icon label-vice role-drag-source" aria-label="Pick up vice-captain badge" onClick={(event) => { event.stopPropagation(); pickupRole("vice_captain"); }} onDragStart={(event) => { event.stopPropagation(); event.dataTransfer.effectAllowed = "move"; event.dataTransfer.setData("text/plain", "vice_captain"); pickupRole("vice_captain"); }} onDragEnd={onDragEnd} onKeyDown={(event) => { if (event.key === " " || event.key === "Enter") { event.preventDefault(); event.stopPropagation(); pickupRole("vice_captain"); } }}>V</button>}
        </> : <>{captain && <abbr className="role-label card-corner-icon label-captain" title="Captain" aria-label="Captain" role="img">C</abbr>}{vice && <abbr className="role-label card-corner-icon label-vice" title="Vice-captain" aria-label="Vice-captain" role="img">V</abbr>}</>}
        {flag && <span className={`flag-icon card-corner-icon ${warningClass}`} title={warningName} aria-label={warningName} role="img">!</span>}
      </span>
      <span className="sr-only">{isXi ? "Starting XI" : "Bench"}{dropDecision && !dropDecision.legal ? `. Cannot drop here: ${dropDecision.reason}` : ""}</span>
    </li>
  );
}

export function Pitch({ xi, bench, captain, vice, label, bankLine, players = [], changes, editable = false, plan, onEdit }: {
  xi: Player[]; bench: Player[]; captain: number | null; vice: number | null; label: string; players?: SearchPlayer[];
  bankLine?: ReactNode; changes?: Map<number, string[]>; editable?: boolean; plan?: Plan; onEdit?: (body: EditBody) => void;
}) {
  const rows = (["GK", "DEF", "MID", "FWD"] as const).map((pos) => xi.filter((p) => p.position === pos));
  const [dragSource, setDragSource] = useState<DragSource | null>(null);
  const dragRef = useRef<DragSource | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const cardInstructionsId = useId();
  const [replacePlayer, setReplacePlayer] = useState<Player | null>(null);
  const [searchOpen, setSearchOpen] = useState(false);
  const originalOutgoing = replacePlayer && plan ? plan.transfers.find(({ in: incoming }) => incoming.id === replacePlayer.id)?.out : undefined;
  const currentMembers = plan ? [...plan.xi, ...plan.bench] : [];
  const replacementBudget = replacePlayer && plan ? (plan.bank_after + replacePlayer.price) / 10 : 0;
  const replacementPosition = replacePlayer?.position === "GK" ? "Goalkeeper" : replacePlayer?.position === "DEF" ? "Defender" : replacePlayer?.position === "MID" ? "Midfielder" : replacePlayer?.position === "FWD" ? "Forward" : undefined;
  const replacementCandidates = players.filter((candidate) => candidate.position === replacementPosition && (!currentMembers.some((member) => member.id === candidate.id) || candidate.id === originalOutgoing?.id));
  const pickUp = (source: DragSource) => {
    dragRef.current = source;
    setDragSource(source);
    setAnnouncement(source.kind === "player" ? `${source.player.name} picked up. Choose a highlighted target, then press Space or Enter to drop.` : `${source.kind === "captain" ? "Captain" : "Vice-captain"} badge picked up. Choose an XI player, then press Space or Enter to drop.`);
  };
  const cancelDrag = () => {
    dragRef.current = null;
    setDragSource(null);
    setAnnouncement("Drag cancelled.");
  };
  const handleDragEnd = () => { window.setTimeout(() => { if (dragRef.current) cancelDrag(); }, 0); };
  const activatePlayer = (target: Player) => {
    if (!dragSource) pickUp({ kind: "player", player: target });
    else finishDrop(target);
  };
  const playerDecision = (target: Player): DropDecision | null => {
    if (!dragSource) return null;
    if (dragSource.kind !== "player") return plan ? captainDropDecision(plan, dragSource.kind, target) : { legal: false, reason: "Plan data is not available." };
    const source = dragSource.player;
    if (!plan) return { legal: false, reason: "Plan data is not available." };
    const sourceXi = plan.xi.some((player) => player.id === source.id);
    const targetXi = plan.xi.some((player) => player.id === target.id);
    const sourceBench = plan.bench.some((player) => player.id === source.id);
    const targetBench = plan.bench.some((player) => player.id === target.id);
    if (source.id === target.id) return { legal: false, reason: "Choose a different player as the drop target." };
    if (sourceXi && targetBench || sourceBench && targetXi) return lineupSwapDecision(plan, source, target);
    if (sourceBench && targetBench) return { legal: true };
    if (sourceXi && targetXi) return { legal: false, reason: "Swap a starting player with someone on the bench." };
    return { legal: false, reason: "This player is not in the proposed squad." };
  };
  const showHover = (target: Player) => {
    const decision = playerDecision(target);
    if (decision) setAnnouncement(decision.legal ? `${target.name} is a legal drop target.` : decision.reason);
  };
  const finishDrop = (target: Player) => {
    if (!dragSource || !plan || !onEdit) return;
    const decision = playerDecision(target);
    if (!decision?.legal) {
      setAnnouncement(decision?.reason ?? "This is not a legal drop target.");
      dragRef.current = null; setDragSource(null); return;
    }
    if (dragSource.kind !== "player") {
      onEdit(dragSource.kind === "captain" ? { captain: target.id } : { vice_captain: target.id });
      setAnnouncement(`${target.name} is now ${dragSource.kind === "captain" ? "captain" : "vice-captain"}.`);
    } else {
      const source = dragSource.player;
      const sourceBench = plan.bench.some((player) => player.id === source.id);
      const targetBench = plan.bench.some((player) => player.id === target.id);
      if (sourceBench && targetBench) {
        onEdit(benchReorderEdit(plan.bench, source, target));
        setAnnouncement(`Moved ${source.name} on the bench.`);
      } else {
        const outgoing = plan.xi.some((player) => player.id === source.id) ? source : target;
        const incoming = outgoing.id === source.id ? target : source;
        onEdit(lineupEdit(outgoing, incoming));
        setAnnouncement(`${source.name} and ${target.name} swapped.`);
      }
    }
    dragRef.current = null; setDragSource(null);
  };
  const finishAddDrop = () => {
    if (!dragSource) { setAnnouncement("Pick up a player, then drop them in this slot to replace them."); return; }
    if (dragSource.kind !== "player") { setAnnouncement("Only a player card can be dropped in the Add player slot."); dragRef.current = null; setDragSource(null); return; }
    setReplacePlayer(dragSource.player);
    setSearchOpen(true);
    setAnnouncement(`${dragSource.player.name} is out. Choose an eligible replacement.`);
    dragRef.current = null; setDragSource(null);
  };
  const selectReplacement = (candidate: SearchPlayer) => {
    if (!replacePlayer || !plan || !onEdit) return;
    const incoming = [...plan.xi, ...plan.bench, ...plan.transfers.map(({ out }) => out)].find((member) => member.id === candidate.id) ?? {
      ...replacePlayer, id: candidate.id, name: candidate.web_name, club: candidate.club_name,
      price: Math.round(candidate.price * 10), status: "a" as const, chance: null, news: "",
      projected_points: candidate.projected_points ?? 0, horizon_points: 0,
    };
    if (candidate.id !== replacePlayer.id) onEdit(replacementEdit(replacePlayer, incoming));
    setReplacePlayer(null); setSearchOpen(false);
    setAnnouncement(`${candidate.web_name} replaces ${replacePlayer.name}.`);
  };
  const moveFocusedTarget = (direction: -1 | 1) => {
    const targets = [...document.querySelectorAll<HTMLElement>('[data-edit-target="true"]')];
    const current = targets.indexOf(document.activeElement as HTMLElement);
    const next = targets[(current + direction + targets.length) % targets.length];
    next?.focus();
  };
  const slotDecision: DropDecision | null = dragSource ? dragSource.kind === "player" ? { legal: true } : { legal: false, reason: "Only a player card can be dropped in the Add player slot." } : null;
  const cardProps = (p: Player, benchOrder?: string) => {
    const decision = playerDecision(p);
    return { p, captain: p.id === captain, vice: p.id === vice, players, benchOrder, change: changes?.get(p.id), editable, instructionsId: cardInstructionsId, dragSource, dropDecision: decision, onPickUp: pickUp, onDrop: finishDrop, onActivate: activatePlayer, onDragHover: showHover, onTargetFocus: (target: Player) => { if (dragSource) showHover(target); }, onCancel: cancelDrag, onDragEnd: handleDragEnd, onMoveTarget: moveFocusedTarget };
  };
  return (
    <section aria-label={label} className="pitch-wrap" onKeyDown={(event) => { if (event.key === "Escape" && dragSource) { event.preventDefault(); cancelDrag(); } }}>
      {editable && <p className="sr-only" id={cardInstructionsId}>Press Space to pick up. Use an arrow key to choose a target, then press Space to drop. Press Escape to cancel.</p>}
      <p className={`drag-status${editable ? " editable" : ""}`} role={editable ? "status" : undefined}>{dragSource ? announcement : editable ? "Drag or tap a player to swap; drag C or V to change captain." : " "}</p>
      <p className="sr-only" aria-live="polite" aria-atomic="true">{announcement}</p>
      {bankLine}
      <div className={`pitch${dragSource ? " has-active-drag" : ""}`}>
        {rows.map((row, i) => <div className="pitch-row" key={i}>
          <span className="position-label">{(["GK", "DEF", "MID", "FWD"] as const)[i]}</span>
          <ul className="line" aria-label={({ GK: "Goalkeeper row", DEF: "Defender row", MID: "Midfielder row", FWD: "Forward row" } as const)[(["GK", "DEF", "MID", "FWD"] as const)[i]]}>
            {row.map((p) => <Card key={p.id} {...cardProps(p)} />)}
          </ul>
        </div>)}
      </div>
      <ul className="bench" aria-label="Bench">
        {bench.map((p, i) => <Card key={p.id} {...cardProps(p, i === 0 ? "Bench GK" : `Bench ${i}`)} />)}
        {editable && plan && onEdit && <li className={`card add-player-slot${dragSource && slotDecision?.legal ? " legal-drop" : ""}${dragSource && slotDecision && !slotDecision.legal ? " illegal-drop" : ""}`} onDragOver={(event) => { event.preventDefault(); setAnnouncement(slotDecision?.legal ? "Add player slot is a legal target." : slotDecision?.reason ?? "Pick up a player to use this slot."); }} onDrop={(event) => { event.preventDefault(); finishAddDrop(); }}>
          {replacePlayer ? <><strong>Replace {replacePlayer.name}</strong>{searchOpen && <PlayerSearch label={`Replace ${replacePlayer.name} with`} players={replacementCandidates} selectedId={originalOutgoing?.id} disabled={(candidate) => candidate.price > replacementBudget} reason={(candidate) => candidate.price > replacementBudget ? `£${(candidate.price - replacementBudget).toFixed(1)}m over your bank` : undefined} onSelect={selectReplacement} />}</> : <button type="button" data-edit-target="true" aria-label="Add player to bench" title={slotDecision && !slotDecision.legal ? slotDecision.reason : undefined} onClick={finishAddDrop} onFocus={() => { if (dragSource) setAnnouncement("Add player slot is ready as a target."); }} onKeyDown={(event) => { if ((event.key === " " || event.key === "Enter") && dragSource) { event.preventDefault(); finishAddDrop(); } }}><span className="add-player-plus" aria-hidden="true">+</span><span className="add-player-label">Add player</span></button>}
        </li>}
      </ul>
    </section>
  );
}

export function CurrentTeamView({ team, players = [] }: { team: CurrentTeam; players?: SearchPlayer[] }) {
  return <><p className="muted">Bank {money(team.bank)} · {team.free_transfers} free transfer{team.free_transfers === 1 ? "" : "s"}</p>
    <Pitch label="Current team" xi={team.xi} bench={team.bench} captain={team.captain} vice={team.vice_captain} players={players} />
  </>;
}
