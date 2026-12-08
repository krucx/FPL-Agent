import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { PauseSteps, type Pause } from "./PauseSteps";
import "./workflow-notifications.css";
import "./workflow-progress.css";

const COPY = {
  run_succeeded: { title: "Run complete", destination: "View Plan", stage: "plan" },
  run_failed: { title: "Run failed", destination: "Review Run", stage: "data" },
  retrospective_ready: { title: "Retrospective ready", destination: "Review Retrospective", stage: "retrospective" },
};

type Notification = {
  id: string;
  gameweek: number | null;
  run_id: string | null;
  occurred_at: string;
} & ({ kind: keyof typeof COPY } | { kind: "run_paused"; stage: string; detail: string; pause: Pause });

function title(notification: Notification) {
  return notification.kind === "run_paused" ? `Paused at ${notification.stage}` : COPY[notification.kind].title;
}

function weekLabel(gameweek: number | null) {
  return gameweek === null ? "Gameweek unavailable" : `Gameweek ${gameweek}`;
}

function destination(notification: Notification & { kind: keyof typeof COPY }) {
  const params = new URLSearchParams();
  if (notification.gameweek !== null) params.set("gw", String(notification.gameweek));
  params.set("stage", COPY[notification.kind].stage);
  if (notification.run_id !== null) params.set("run", notification.run_id);
  return `/?${params}`;
}

// Which notifications this browser has already shown; a convenience, so failures are ignored.
const SEEN_KEY = "fpl-seen-notifications";

function readSeen(): string[] {
  try {
    const saved: unknown = JSON.parse(window.localStorage.getItem(SEEN_KEY) ?? "[]");
    return Array.isArray(saved) ? saved as string[] : [];
  } catch {
    return [];
  }
}

export function WorkflowNotifications({ onFollow }: { onFollow: () => void }) {
  const [open, setOpen] = useState(false);
  const [notifications, setNotifications] = useState<Notification[] | null>(null);
  const [offline, setOffline] = useState(false);
  const [seen, setSeen] = useState(readSeen);

  useEffect(() => {
    let stopped = false;
    let timer: number;
    async function poll() {
      try {
        const result = await api<Notification[]>("/workflow/notifications");
        if (stopped) return;
        setNotifications(result);
        setOffline(false);
      } catch {
        if (!stopped) setOffline(true);
      } finally {
        if (!stopped) timer = window.setTimeout(poll, 3000);
      }
    }
    void poll();
    return () => { stopped = true; window.clearTimeout(timer); };
  }, []);

  useEffect(() => {
    if (!open || !notifications) return;
    const ids = notifications.map((notification) => notification.id);
    setSeen(ids);
    try { window.localStorage.setItem(SEEN_KEY, JSON.stringify(ids)); } catch { /* the count returns next visit */ }
  }, [open, notifications]);

  const newest = notifications?.[0];
  const unseen = open ? 0 : notifications?.filter((notification) => !seen.includes(notification.id)).length ?? 0;
  return <>
    <button
      type="button"
      className="notification-trigger button-quiet"
      aria-expanded={open}
      aria-controls="workflow-notifications"
      onClick={() => setOpen(!open)}
    >
      Notifications{" "}
      {unseen > 0 && <span className="notification-count">{unseen}<span className="sr-only"> new</span></span>}
    </button>
    <div role="status" className="sr-only">
      {newest && <span key={newest.id}>{weekLabel(newest.gameweek)}. {title(newest)}.</span>}
    </div>
    <section id="workflow-notifications" className="notification-panel" aria-label="Notifications" hidden={!open}>
      {offline && <p>Unable to refresh notifications. Reconnecting…</p>}
      {notifications === null && !offline && <p>Loading notifications…</p>}
      {notifications?.length === 0 && <p>No workflow notifications yet.</p>}
      {newest && <ul>
        {notifications.map((notification) => {
          const follow = () => { setOpen(false); onFollow(); };
          const time = <time dateTime={notification.occurred_at}>{new Date(notification.occurred_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}</time>;
          // A paused Run says what unblocks it here, in the same words as the progress card.
          if (notification.kind === "run_paused") return <li key={notification.id}>
            <div className="notification-paused">
              <span className="notification-gameweek">{weekLabel(notification.gameweek)}</span>
              <span className="notification-title">{title(notification)}</span>
              {time}
              <p>{notification.detail}</p>
              <PauseSteps pause={notification.pause} onFollow={follow} />
            </div>
          </li>;
          const copy = COPY[notification.kind];
          return <li key={notification.id}>
            <Link to={destination(notification)} onClick={(event) => {
              if (event.button || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
              follow();
            }}>
              <span className="notification-gameweek">{weekLabel(notification.gameweek)}</span>
              <span className="notification-title">{title(notification)}</span>
              <span className="notification-destination">{copy.destination} <span aria-hidden="true">→</span></span>
              {time}
            </Link>
          </li>;
        })}
      </ul>}
    </section>
  </>;
}
