import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import "./workflow-notifications.css";

const COPY = {
  run_succeeded: { title: "Run complete", destination: "View Plan", stage: "plan" },
  run_failed: { title: "Run failed", destination: "Review Run", stage: "data" },
  retrospective_ready: { title: "Retrospective ready", destination: "Review Retrospective", stage: "retrospective" },
};

interface Notification {
  id: string;
  kind: keyof typeof COPY;
  gameweek: number | null;
  run_id: string | null;
  occurred_at: string;
}

function weekLabel(gameweek: number | null) {
  return gameweek === null ? "Gameweek unavailable" : `Gameweek ${gameweek}`;
}

function destination(notification: Notification) {
  const params = new URLSearchParams();
  if (notification.gameweek !== null) params.set("gw", String(notification.gameweek));
  params.set("stage", COPY[notification.kind].stage);
  if (notification.run_id !== null) params.set("run", notification.run_id);
  return `/?${params}`;
}

export function WorkflowNotifications({ onFollow }: { onFollow: () => void }) {
  const [open, setOpen] = useState(false);
  const [notifications, setNotifications] = useState<Notification[] | null>(null);
  const [offline, setOffline] = useState(false);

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

  const newest = notifications?.[0];
  return <>
    <button
      type="button"
      className="notification-trigger button-quiet"
      aria-expanded={open}
      aria-controls="workflow-notifications"
      onClick={() => setOpen(!open)}
    >
      Notifications
      {newest && <span className="notification-count">{notifications.length}</span>}
    </button>
    <div role="status" className="sr-only">
      {newest && <span key={newest.id}>{weekLabel(newest.gameweek)}. {COPY[newest.kind].title}.</span>}
    </div>
    <section id="workflow-notifications" className="notification-panel" aria-label="Notifications" hidden={!open}>
      {offline && <p>Unable to refresh notifications. Reconnecting…</p>}
      {notifications === null && !offline && <p>Loading notifications…</p>}
      {notifications?.length === 0 && <p>No workflow notifications yet.</p>}
      {newest && <ul>
        {notifications.map((notification) => {
          const copy = COPY[notification.kind];
          return <li key={notification.id}>
            <Link to={destination(notification)} onClick={(event) => {
              if (event.button || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
              setOpen(false);
              onFollow();
            }}>
              <span className="notification-gameweek">{weekLabel(notification.gameweek)}</span>
              <span className="notification-title">{copy.title}</span>
              <span className="notification-destination">{copy.destination} <span aria-hidden="true">→</span></span>
              <time dateTime={notification.occurred_at}>{new Date(notification.occurred_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}</time>
            </Link>
          </li>;
        })}
      </ul>}
    </section>
  </>;
}
