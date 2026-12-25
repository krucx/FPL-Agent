import * as Dialog from "@radix-ui/react-dialog";
import { useMemo, useRef, useState } from "react";
import { Avatar } from "../players/PlayerSearch";
import { rankPlayers, type Player as SearchPlayer } from "../players/search";
import { money } from "./format";
import type { Plan, Player } from "./types";
import "./replace-modal.css";

// What the Review adds per player for this modal: all facts from the current Snapshot.
export type Insight = {
  projected_points: number; form: number; ownership: number;
  fixtures: { gameweek: number; opponent: string; home: boolean; difficulty: number }[];
};
type Sort = "projected" | "form" | "price";
const SORTS: { key: Sort; label: string }[] = [{ key: "projected", label: "Projected" }, { key: "form", label: "Form" }, { key: "price", label: "Price" }];
const POSITION_NAME = { GK: "Goalkeeper", DEF: "Defender", MID: "Midfielder", FWD: "Forward" } as const;
export const CLUB_LIMIT = 3;

// The reason a candidate cannot join the squad once `outgoing` leaves, or undefined.
export function clubLimitReason(plan: Plan, outgoing: Player, candidate: SearchPlayer): string | undefined {
  const sameClub = [...plan.xi, ...plan.bench].filter((member) => member.id !== outgoing.id && member.club === candidate.club_code).length;
  return sameClub >= CLUB_LIMIT ? `Already ${CLUB_LIMIT} from ${candidate.club_name}` : undefined;
}

export function ReplaceModal({ outgoing, plan, players, insights, onPick, onClose }: {
  outgoing: Player; plan: Plan; players: SearchPlayer[]; insights: Record<string, Insight>;
  onPick: (candidate: SearchPlayer) => void; onClose: () => void;
}) {
  // The modal has no Dialog.Trigger, so Radix cannot return focus; give it back to whatever opened us.
  const opener = useRef(document.activeElement);
  const [query, setQuery] = useState(""); const [club, setClub] = useState(""); const [maxPrice, setMaxPrice] = useState(""); const [available, setAvailable] = useState("");
  const [sort, setSort] = useState<Sort>("projected");
  // Money is in tenths of £1m (integers): the Plan's own figures, and what each row costs.
  const spend = plan.bank_after + outgoing.price;
  const originalOutgoing = plan.transfers.find(({ in: incoming }) => incoming.id === outgoing.id)?.out;
  // A player the Plan sells costs his Selling price to keep; anyone else costs the current price.
  const sellingPrices = useMemo(() => new Map(plan.transfers.map(({ out }) => [out.id, out.price])), [plan.transfers]);
  const cost = (candidate: SearchPlayer) => sellingPrices.get(candidate.id) ?? Math.round(candidate.price * 10);
  const pool = useMemo(() => {
    const squad = new Set([...plan.xi, ...plan.bench].map((member) => member.id));
    return players.filter((candidate) => candidate.position === POSITION_NAME[outgoing.position] && (!squad.has(candidate.id) || candidate.id === originalOutgoing?.id));
  }, [originalOutgoing?.id, outgoing.position, plan.bench, plan.xi, players]);
  const clubs = useMemo(() => [...new Set(pool.map((candidate) => candidate.club_code))].sort(), [pool]);
  const projected = (candidate: SearchPlayer) => insights[candidate.id]?.projected_points ?? -Infinity;
  const metric: Record<Sort, (candidate: SearchPlayer) => number> = { projected, form: (candidate) => insights[candidate.id]?.form ?? -Infinity, price: cost };
  const rows = useMemo(() => {
    const filtered = pool.filter((candidate) => (!club || candidate.club_code === club) && (!maxPrice || cost(candidate) <= Math.round(Number(maxPrice) * 10)) && (!available || (available === "Available") === (candidate.availability === "Available")));
    return rankPlayers(filtered, query).sort((a, b) => metric[sort](b) - metric[sort](a) || projected(b) - projected(a) || a.id - b.id);
  }, [available, club, insights, maxPrice, pool, query, sort, sellingPrices]);
  return <Dialog.Root open onOpenChange={(open) => { if (!open) onClose(); }}>
    <Dialog.Portal>
      <Dialog.Overlay className="replace-overlay" />
      <Dialog.Content className="replace-modal" aria-describedby={undefined} onCloseAutoFocus={(event) => {
        event.preventDefault();
        if (opener.current instanceof HTMLElement && opener.current.isConnected) opener.current.focus();
      }}>
        <header className="replace-head">
          <Dialog.Title>Replace {outgoing.name}</Dialog.Title>
          <p className="muted">Only {POSITION_NAME[outgoing.position].toLowerCase()}s are listed. {spend >= 0 ? `${money(spend)} to spend on this swap.` : `${money(-spend)} over budget before this swap.`}</p>
          <Dialog.Close className="replace-close" aria-label="Close" title="Close"><svg aria-hidden="true" focusable="false" viewBox="0 0 20 20"><path d="m5 5 10 10M15 5 5 15" /></svg></Dialog.Close>
        </header>
        <div className="replace-filters">
          <input type="search" aria-label="Search by name" placeholder="Search by name" value={query} onChange={(event) => setQuery(event.target.value)} />
          <label>Club<select aria-label="Filter by club" value={club} onChange={(event) => setClub(event.target.value)}><option value="">Any</option>{clubs.map((value) => <option key={value}>{value}</option>)}</select></label>
          <label>Max price<input aria-label="Max price" inputMode="decimal" type="number" min="0" step="0.1" value={maxPrice} onChange={(event) => setMaxPrice(event.target.value)} /></label>
          <label>Availability<select aria-label="Filter by availability" value={available} onChange={(event) => setAvailable(event.target.value)}><option value="">Any</option><option>Available</option><option>Unavailable</option></select></label>
        </div>
        <div className="replace-sort" role="group" aria-label="Sort by">
          <span>Sort by</span>{SORTS.map(({ key, label }) => <button key={key} type="button" aria-pressed={sort === key} onClick={() => setSort(key)}>{label}</button>)}
          <span className="replace-count" aria-live="polite">{rows.length} {rows.length === 1 ? "player" : "players"}</span>
        </div>
        <ul className="replace-list" role="listbox" aria-label="Replacement players">
          {rows.length ? rows.map((candidate) => {
            const info = insights[candidate.id]; const reason = clubLimitReason(plan, outgoing, candidate);
            const price = cost(candidate); const left = spend - price; const now = Math.round(candidate.price * 10);
            return <li key={candidate.id} role="option" aria-selected={candidate.id === originalOutgoing?.id} aria-disabled={Boolean(reason)} className={`replace-row${reason ? " disabled" : ""}`} tabIndex={reason ? -1 : 0}
              onClick={() => { if (!reason) onPick(candidate); }} onKeyDown={(event) => { if ((event.key === "Enter" || event.key === " ") && !reason) { event.preventDefault(); onPick(candidate); } }}>
              <Avatar player={candidate} size="small" />
              <div className="replace-main"><h3>{candidate.web_name}</h3><small>{candidate.club_name}</small></div>
              <dl className="replace-stats">
                <div><dt className="sr-only">Price</dt><dd><strong>{money(price)}</strong>{price !== now && <small className="replace-now"> now {money(now)}</small>}</dd></div>
                <div><dt className="sr-only">Form</dt><dd>Form {info ? info.form.toFixed(1) : "–"}</dd></div>
                <div><dt className="sr-only">Projected points</dt><dd>{info ? `${info.projected_points.toFixed(1)} pts` : "–"}</dd></div>
                <div><dt className="sr-only">Ownership</dt><dd>{info ? `${info.ownership.toFixed(1)}%` : "–"}</dd></div>
              </dl>
              <ol className="replace-fixtures" aria-label="Next fixtures">{(info?.fixtures ?? []).map((fixture, index) => <li key={index} className={`fdr-${fixture.difficulty}`} title={`Gameweek ${fixture.gameweek}, difficulty ${fixture.difficulty} of 5`}>{fixture.opponent} ({fixture.home ? "H" : "A"})</li>)}</ol>
              <span className={`availability ${candidate.availability === "Available" ? "available" : "unavailable"}`}>{candidate.availability}</span>
              <small className={`replace-fit ${left >= 0 ? "fits" : "over"}`}>{left >= 0 ? `✓ ${money(left)} left` : `${money(-left)} over`}</small>
              {reason && <small className="player-reason">{reason}</small>}
            </li>;
          }) : <li role="option" aria-disabled="true" aria-selected="false" className="no-results">No matching players</li>}
        </ul>
      </Dialog.Content>
    </Dialog.Portal>
  </Dialog.Root>;
}
