import { useState } from "react";
import type { Player, Plan } from "./types";
import { money, pts, signed } from "./format";
import { Pitch } from "./Pitch";

export interface EditBody {
  swap?: { out: number; in: number };
  captain?: number;
}

export function PlanDiff({
  plan,
  candidates,
  busy,
  onEdit,
}: {
  plan: Plan;
  candidates: Player[];
  busy: boolean;
  onEdit: (body: EditBody) => void;
}) {
  const squad = [...plan.xi, ...plan.bench];
  const inSquad = new Set(squad.map((p) => p.id));
  const [out, setOut] = useState<number | "">("");
  const [inn, setInn] = useState<number | "">("");
  const outPos = squad.find((p) => p.id === out)?.position;
  const options = candidates.filter((c) => !inSquad.has(c.id) && (!outPos || c.position === outPos));
  return (
    <section aria-label="Proposed Plan">
      <h2>Proposed Plan for GW{plan.gameweek}</h2>
      <ul className="transfers">
        {plan.transfers.length === 0 && <li>No transfers; the free transfer is banked.</li>}
        {plan.transfers.map((t) => (
          <li key={t.in.id}>
            <span className="out">
              {t.out.name} out ({money(t.out.price)})
            </span>{" "}
            →{" "}
            <span className="in">
              {t.in.name} in ({money(t.in.price)})
            </span>{" "}
            <span className="muted">{signed(t.points_diff)} over {plan.horizon} GWs</span>
          </li>
        ))}
      </ul>
      <dl className="facts">
        <dt>Bank after</dt>
        <dd>{money(plan.bank_after)}</dd>
        <dt>Hit cost</dt>
        <dd>{plan.hit_cost === 0 ? "No hit" : `−${plan.hit_cost} points`}</dd>
        <dt>Captain</dt>
        <dd>{plan.captain.name}</dd>
        <dt>Vice-captain</dt>
        <dd>{plan.vice_captain.name}</dd>
        <dt>Projected points</dt>
        <dd>
          {pts(plan.projected_points)} vs {pts(plan.keep_points)} keeping the current team (
          {signed(plan.net_gain)} after the hit)
        </dd>
      </dl>
      <Pitch
        label="Proposed team"
        xi={plan.xi}
        bench={plan.bench}
        captain={plan.captain.id}
        vice={plan.vice_captain.id}
      />
      <details className="edit">
        <summary>Edit this Plan</summary>
        <label>
          Captain{" "}
          <select
            value={plan.captain.id}
            disabled={busy}
            onChange={(e) => onEdit({ captain: Number(e.target.value) })}
          >
            {plan.xi.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
        <fieldset>
          <legend>Swap a player</legend>
          <label>
            Swap out{" "}
            <select value={out} onChange={(e) => { setOut(e.target.value ? Number(e.target.value) : ""); setInn(""); }}>
              <option value="">Choose…</option>
              {squad.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Swap in{" "}
            <select value={inn} onChange={(e) => setInn(e.target.value ? Number(e.target.value) : "")}>
              <option value="">Choose…</option>
              {options.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} ({money(p.price)})
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            disabled={busy || out === "" || inn === ""}
            onClick={() => out !== "" && inn !== "" && onEdit({ swap: { out, in: inn } })}
          >
            Re-optimise with this swap
          </button>
        </fieldset>
      </details>
    </section>
  );
}
