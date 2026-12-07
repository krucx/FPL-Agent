import { money, signed } from "../review/format";

// The Plan as a Run saved it (backend: fpl_agent.plan.model.Plan).
interface SavedPlanDoc {
  transfers?: { out_name: string; in_name: string; in_id: number }[];
  starting_xi?: number[];
  bench?: number[];
  captain?: number;
  vice_captain?: number;
  hit_cost?: number;
  bank_after?: number;
  projected_points?: number;
  net_gain?: number;
  names?: Record<string, string>;
}

export function SavedPlan({ plan, startedAt, approved }: { plan: Record<string, unknown>; startedAt: string; approved: boolean }) {
  const doc = plan as SavedPlanDoc;
  const name = (id: number | undefined) => (id === undefined ? "—" : doc.names?.[String(id)] ?? `player ${id}`);
  const list = (ids: number[] | undefined) => ids?.map(name).join(", ") || "—";
  return <div className="panel">
    <h2>Saved Plan</h2>
    <p className="muted">Read-only. As proposed by the Run of {new Date(startedAt).toLocaleString()} · {approved ? "Approved" : "Not approved"}.</p>
    <h3 className="font-semibold">Transfers</h3>
    {doc.transfers?.length ? <ul>{doc.transfers.map((t) => <li key={t.in_id}>{t.out_name} → {t.in_name}</li>)}</ul> : <p>No transfers.</p>}
    <dl className="grid gap-3">
      <div><dt className="font-semibold">Captain</dt><dd className="m-0">{name(doc.captain)} · vice-captain {name(doc.vice_captain)}</dd></div>
      <div><dt className="font-semibold">Starting XI</dt><dd className="m-0">{list(doc.starting_xi)}</dd></div>
      <div><dt className="font-semibold">Bench order</dt><dd className="m-0">{list(doc.bench)}</dd></div>
      <div><dt className="font-semibold">Hit cost</dt><dd className="m-0">{doc.hit_cost ? `−${doc.hit_cost} points` : "none"}</dd></div>
      {doc.bank_after !== undefined && <div><dt className="font-semibold">Bank after</dt><dd className="m-0">{money(doc.bank_after)}</dd></div>}
      {doc.projected_points !== undefined && <div><dt className="font-semibold">Projected points</dt><dd className="m-0">{doc.projected_points.toFixed(1)}{doc.net_gain !== undefined && ` (${signed(doc.net_gain)} net)`}</dd></div>}
    </dl>
  </div>;
}
