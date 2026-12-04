import type { Checklist } from "./types";

export function ChecklistView({ checklist }: { checklist: Checklist }) {
  return (
    <section aria-label="Manual checklist">
      <h2>Approved. Apply it by hand</h2>
      <p>
        Nothing has been changed on FPL. Follow these steps; it takes about 30 seconds.
      </p>
      <p>
        <a className="primary" href={checklist.fpl_url} target="_blank" rel="noreferrer">
          Open the FPL transfers page
        </a>
      </p>
      <ol>
        {checklist.steps.map((s) => (
          <li key={s.n}>
            <label>
              <input type="checkbox" /> {s.text}
            </label>
          </li>
        ))}
      </ol>
    </section>
  );
}
