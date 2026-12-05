import { useEffect, useRef, useState } from "react";
import type { ChipReport } from "./types";
import "./chips.css";

const statusLabel = (status: string, usedEvent: number | null) => {
  if (status === "used") return `Used in GW${usedEvent ?? "unknown"}`;
  if (status === "expired") return "Expired";
  if (status === "upcoming") return "Upcoming";
  return "Available";
};

function ChipGlyph({ iconKey }: { iconKey: string }) {
  const shared = {
    "aria-hidden": true as const,
    focusable: false as const,
    viewBox: "0 0 40 40",
    "data-icon-key": iconKey,
  };
  switch (iconKey) {
    case "bboost":
      return <svg {...shared}><path d="M11 11v10M29 11v10M11 16h18M14 16v11M26 16v11M9 27h22" /></svg>;
    case "wildcard":
      return <svg {...shared}><path d="m20 5 3.2 9.2L33 17.5l-9.8 3.2L20 30l-3.2-9.3L7 17.5l9.8-3.3L20 5Z" /><path d="M30 5v6M27 8h6M9 27v6M6 30h6" /></svg>;
    case "freehit":
      return <svg {...shared}><path d="M22 4 10 22h9l-1 14 13-21h-9l2-11Z" /></svg>;
    case "3xc":
      return <svg {...shared}><path d="m7 12 9 7 4-11 5 11 8-7-3 19H10L7 12Z" /><path d="M12 34h16" /></svg>;
    default:
      return <svg {...shared}><path d="m20 5 13 7.5v15L20 35 7 27.5v-15L20 5Z" /><circle cx="20" cy="20" r="5" /><path d="M20 8v3M32 20h-3M20 32v-3M8 20h3" /></svg>;
  }
}

export function ChipPanel({ chips, showWarnings = true }: { chips: ChipReport; showWarnings?: boolean }) {
  const [openChip, setOpenChip] = useState<string | null>(null);
  const panelRef = useRef<HTMLElement>(null);
  const triggerRefs = useRef(new Map<string, HTMLButtonElement>());

  useEffect(() => {
    if (!openChip) return;
    const closeAndRestore = () => {
      triggerRefs.current.get(openChip)?.focus();
      setOpenChip(null);
    };
    const onPointerDown = (event: PointerEvent) => {
      if (event.target instanceof Node && !panelRef.current?.contains(event.target)) {
        event.preventDefault();
        closeAndRestore();
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        closeAndRestore();
      }
    };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [openChip]);

  if (chips.slots.length === 0 && (!showWarnings || chips.warnings.length === 0)) return null;
  return (
    <section aria-label="Chips" ref={panelRef}>
      <h2>Chips</h2>
      {showWarnings && chips.warnings.length > 0 && (
        <div role="alert" className="warnings">
          <ul>{chips.warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul>
        </div>
      )}
      {chips.slots.length > 0 && <ul className="chips" aria-label="Chip windows">
        {chips.slots.map((slot, index) => {
          const advice = chips.advice.find((item) =>
            item.name === slot.name && item.window_start === slot.start && item.window_stop === slot.stop
          );
          const recommended = chips.recommended?.name === slot.name &&
            chips.recommended.window_start === slot.start && chips.recommended.window_stop === slot.stop;
          const scheduled = chips.schedule?.find((item) => item.name === slot.name && item.window_start === slot.start && item.window_stop === slot.stop);
          const state = statusLabel(slot.status, slot.used_event);
          const chipId = `${slot.name}-${slot.start}-${slot.stop}-${index}`;
          const isOpen = openChip === chipId;
          return (
            <li className="chip-item" key={`${slot.name}-${slot.start}-${index}`} data-status={slot.status}>
              <div className="chip-details">
                <button
                  className="chip-trigger"
                  type="button"
                  title={advice?.reason ?? `${slot.label}: ${state}`}
                  aria-expanded={isOpen}
                  aria-controls={`chip-helper-${chipId}`}
                  ref={(element) => {
                    if (element) triggerRefs.current.set(chipId, element);
                    else triggerRefs.current.delete(chipId);
                  }}
                  onClick={() => setOpenChip(isOpen ? null : chipId)}
                >
                  <span className={`chip-icon chip-icon-${slot.status}`}>
                    <ChipGlyph iconKey={slot.icon_key} />
                  </span>
                  <span className="chip-title">{slot.label}</span>
                  <span className="chip-state">{state}</span>
                  <span className="chip-window">GW{slot.start}–{slot.stop}</span>
                  {!slot.supported && <span className="chip-unsupported">Unsupported</span>}
                  {recommended && <span className="chip-recommended-mark"><span aria-hidden="true">★</span><span className="chip-sr-only">Recommended</span></span>}
                </button>
                {isOpen && (advice || recommended || scheduled) && (
                  <div id={`chip-helper-${chipId}`} className="chip-popover" role="note" aria-label={`${slot.label} details`}>
                    {recommended && <strong>Recommended this Gameweek</strong>}
                    {advice && <p>{advice.reason}</p>}
                    {scheduled && <div className="chip-schedule">
                      <strong>Scheduled: GW{scheduled.gameweek}</strong>
                      <p>{scheduled.reason}</p>
                      {scheduled.provisional && <span>Provisional beyond published fixtures</span>}
                      {scheduled.use_it_or_lose_it && <span>Use it or lose it</span>}
                    </div>}
                  </div>
                )}
              </div>
            </li>
          );
        })}
      </ul>}
    </section>
  );
}
