import "./chips.css";

// The Chip's own confirmation on the Approval screen, separate from the Approval itself.
// Declining returns to the Plan, which is recalculated without the Chip before Approval.
export function ChipConfirm({
  label,
  reason,
  checked,
  busy,
  onChange,
  onDecline,
}: {
  label: string;
  reason: string | null;
  checked: boolean;
  busy: boolean;
  onChange: (v: boolean) => void;
  onDecline: () => void;
}) {
  return (
    <fieldset className="chip-confirm">
      <legend>Chip</legend>
      {reason && <p>{reason}</p>}
      <label>
        <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} /> I confirm
        playing {label} in this Gameweek
      </label>
      <p className="muted">
        This Plan is built around {label}. To approve it without the Chip, decline it: the Plan is
        recalculated without it first.
      </p>
      <button type="button" className="button-secondary" disabled={busy} onClick={onDecline}>
        Decline {label} and recalculate
      </button>
    </fieldset>
  );
}
