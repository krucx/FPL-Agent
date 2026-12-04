import type { ChipAdvice } from "./types";
import "./chips.css";

// The chip's own confirmation on the Approve screen, separate from the Approval itself.
export function ChipConfirm({
  chip,
  checked,
  onChange,
}: {
  chip: ChipAdvice;
  checked: boolean;
  onChange: (v: boolean) => void;
}) {
  return (
    <fieldset className="chip-confirm">
      <legend>Chip</legend>
      <p>{chip.reason}</p>
      <label>
        <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} /> I also want to
        play {chip.label} in this Gameweek
      </label>
      <p className="muted">Left unticked, the Plan is approved without the chip.</p>
    </fieldset>
  );
}
