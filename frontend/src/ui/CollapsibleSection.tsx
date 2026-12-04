import { useEffect, useState, type ReactNode } from "react";

interface Props {
  id: string;
  title: string;
  children: ReactNode;
  defaultOpen?: boolean;
  summary?: string;
  regionLabel?: string;
}

const storagePrefix = "fpl-section:";

function readOpenState(id: string, defaultOpen: boolean) {
  try {
    const saved = window.localStorage.getItem(`${storagePrefix}${id}`);
    return saved === null ? defaultOpen : saved === "open";
  } catch {
    return defaultOpen;
  }
}

export function CollapsibleSection({ id, title, children, defaultOpen = true, summary, regionLabel }: Props) {
  const [open, setOpen] = useState(() => readOpenState(id, defaultOpen));
  const headingId = `section-heading-${id}`;
  const contentId = `section-content-${id}`;

  useEffect(() => {
    try {
      window.localStorage.setItem(`${storagePrefix}${id}`, open ? "open" : "closed");
    } catch {
      // Storage may be disabled; the control still works for this page view.
    }
  }, [id, open]);

  return (
    <section className="collapsible-section" aria-label={regionLabel} aria-labelledby={regionLabel ? undefined : headingId}>
      <header className="collapsible-heading">
        <h2 id={headingId}>
          <button
            className="collapsible-trigger"
            type="button"
            aria-expanded={open}
            aria-controls={contentId}
            onClick={() => setOpen((current) => !current)}
          >
            <span className="collapsible-title">{title}</span>
            {summary && !open && <span className="collapsible-summary">{summary}</span>}
            <span className="collapsible-indicator" aria-hidden="true" />
          </button>
        </h2>
      </header>
      <div id={contentId} className="collapsible-content" hidden={!open}>
        {children}
      </div>
    </section>
  );
}
