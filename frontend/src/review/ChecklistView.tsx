import type { Checklist } from "./types";

export function ChecklistView({ checklist }: { checklist: Checklist }) {
  const applied = checklist.apply?.success === true;
  return (
    <section aria-label="Manual checklist">
      <h2>{applied ? "Applied and confirmed" : "Approved. Apply it by hand"}</h2>
      {checklist.apply && (
        <p role={applied ? "status" : "alert"}>{checklist.apply.message}</p>
      )}
      {!applied && <p>Follow these steps; it takes about 30 seconds.</p>}
      {!applied && (
      <p>
        <a className="primary" href={checklist.fpl_url} target="_blank" rel="noreferrer">
          Open the FPL transfers page
        </a>
      </p>
      )}
      {!applied && <ol>
        {checklist.steps.map((s) => (
          <li key={s.n}>
            <label>
              <input type="checkbox" /> {s.text}
            </label>
          </li>
        ))}
      </ol>}
    </section>
  );
}
