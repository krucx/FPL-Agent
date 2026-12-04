import type { ChipReport } from "./types";
import "./chips.css";

const statusLabel = (status: string, usedEvent: number | null) => {
  if (status === "used") return `Used in GW${usedEvent ?? "unknown"}`;
  if (status === "expired") return "Expired";
  if (status === "upcoming") return "Upcoming";
  return "Available";
};

export function ChipPanel({ chips, showWarnings = true }: { chips: ChipReport; showWarnings?: boolean }) {
  if (chips.slots.length === 0) return null;
  return (
    <section aria-label="Chips">
      <h2>Chips</h2>
      {showWarnings && chips.warnings.length > 0 && (
        <div role="alert" className="warnings">
          <ul>{chips.warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul>
        </div>
      )}
      <ul className="chips" aria-label="Chip windows">
        {chips.slots.map((slot, index) => {
          const advice = chips.advice.find((item) =>
            item.name === slot.name && item.window_start === slot.start && item.window_stop === slot.stop
          );
          const recommended = chips.recommended?.name === slot.name &&
            chips.recommended.window_start === slot.start && chips.recommended.window_stop === slot.stop;
          const state = statusLabel(slot.status, slot.used_event);
          return (
            <li className="chip-item" key={`${slot.name}-${slot.start}-${index}`} data-status={slot.status}>
              <details className="chip-details">
                <summary title={advice?.reason ?? `${slot.label}: ${state}`}>
                  <span className={`chip-icon chip-icon-${slot.status}`} aria-hidden="true">
                    <span className="chip-glyph">{slot.icon_key.slice(0, 2).toUpperCase()}</span>
                  </span>
                  <span className="chip-title">{slot.label}</span>
                  <span className="chip-state">{state}</span>
                  <span className="chip-window">GW{slot.start}–{slot.stop}</span>
                  {!slot.supported && <span className="chip-unsupported">Unsupported</span>}
                  {recommended && <span className="chip-recommended-mark">Recommended</span>}
                </summary>
                {(advice || recommended) && (
                  <div className="chip-popover" role="note">
                    {recommended && <strong>Recommended this Gameweek</strong>}
                    {advice && <p>{advice.reason}</p>}
                  </div>
                )}
              </details>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
