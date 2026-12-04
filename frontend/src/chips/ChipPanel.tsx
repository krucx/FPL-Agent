import type { ChipReport } from "./types";
import "./chips.css";

export function ChipPanel({ chips, showWarnings = true }: { chips: ChipReport; showWarnings?: boolean }) {
  if (chips.slots.length === 0) return null;
  const advice = new Map(chips.advice.map((a) => [a.name, a]));
  return (
    <section aria-label="Chips">
      <h2>Chips</h2>
      {showWarnings && chips.warnings.length > 0 && (
        <div role="alert" className="warnings">
          <ul>
            {chips.warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </div>
      )}
      {chips.recommended && (
        <p className="chip-recommended">
          <strong>Play {chips.recommended.label}</strong> this Gameweek. {chips.recommended.reason}
        </p>
      )}
      <ul className="chips">
        {chips.slots.map((s) => {
          const a = advice.get(s.name);
          return (
            <li key={`${s.name}-${s.start}`} data-status={s.status}>
              <span className="chip-name">{s.label}</span>{" "}
              <span className="tag">{s.status}</span>{" "}
              <span className="muted">
                GW{s.start} to GW{s.stop}
              </span>
              {!s.supported && <span className="flag"> Unsupported</span>}
              {a && a.name !== chips.recommended?.name &&<div className="muted">{a.reason}</div>}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
