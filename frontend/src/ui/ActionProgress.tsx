import type { ReactNode } from "react";
import "./action-progress.css";

export type ActionStatus = "running" | "waiting" | "succeeded" | "failed";

export interface ActionProgressProps {
  title: string;
  status: ActionStatus;
  // The step being worked on, or how the work ended.
  detail: string;
  // Omitted while running: the bar shows activity without a guessed percentage.
  percent?: number;
  // The bar is shown while work runs or once it succeeded, unless set otherwise.
  showBar?: boolean;
  completed?: string[];
  completedNoun?: "task" | "step";
  // The heading level inside a page; a small label otherwise.
  headingLevel?: 2 | 3;
  // Names the region and the bar; the title by default.
  label?: string;
  barLabel?: string;
  meta?: ReactNode;
  className?: string;
  stage?: string;
  // Announce step changes. Off where the page already announces this work another way.
  live?: boolean;
  // What to do next, and anything else that belongs with this work.
  children?: ReactNode;
}

export function Spinner() {
  return <span className="spinner" aria-hidden="true" />;
}

// The one way the app shows work that takes more than a moment: what is being done now,
// a progress bar, the steps already completed, and how it ended.
export function ActionProgress({
  title, status, detail, percent, showBar, completed = [], completedNoun = "step", headingLevel, label, barLabel, meta, className, stage, live = true, children,
}: ActionProgressProps) {
  const value = percent === undefined ? undefined : Math.round(Math.max(0, Math.min(100, percent)));
  const bar = showBar ?? (status === "running" || status === "succeeded");
  const Heading = headingLevel ? (`h${headingLevel}` as const) : "strong";
  const count = completed.length;
  const noun = `${completedNoun}${count === 1 ? "" : "s"}`;
  const classes = ["action-progress", `is-${status}`, className].filter(Boolean).join(" ");
  return <section className={classes} aria-label={label ?? title} data-work-stage={stage}>
    <div className="action-progress-heading">
      {status === "running" && <Spinner />}
      <Heading>{title}</Heading>
      {meta}
    </div>
    {bar && <div className="action-progress-meter">
      <div className="action-progress-track" role="progressbar" aria-label={barLabel ?? `${title} progress`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={value} aria-valuetext={value === undefined ? detail : undefined}>
        <span style={value === undefined ? undefined : { width: `${value}%` }} />
      </div>
      {value !== undefined && <span aria-hidden="true">{value}%</span>}
    </div>}
    <p aria-live={live ? "polite" : undefined} aria-atomic={live || undefined} className="action-progress-detail">
      {live && <span className="sr-only">{title}. </span>}{detail}
    </p>
    {children}
    {count > 0 && <details>
      <summary>{count} completed {noun}</summary>
      <ul>{completed.map((item) => <li key={item}>{item}</li>)}</ul>
    </details>}
    {count > 0 && <p className="action-progress-latest">Latest completed · {completed.at(-1)}</p>}
  </section>;
}

// A button that shows it is working and cannot be pressed twice.
export function BusyButton({ busy, busyLabel, disabled, className, onClick, children, ...rest }: {
  busy: boolean; busyLabel: string; disabled?: boolean; className: string; onClick: () => void; children: ReactNode;
} & Omit<React.ButtonHTMLAttributes<HTMLButtonElement>, "onClick" | "disabled" | "className" | "children" | "type">) {
  return <button {...rest} type="button" className={`${className} busy-button`} disabled={busy || disabled} aria-busy={busy} onClick={onClick}>
    {busy && <Spinner />}{busy ? busyLabel : children}
  </button>;
}
