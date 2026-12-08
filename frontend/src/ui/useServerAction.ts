import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import type { ActionProgressProps } from "./ActionProgress";

export type ActionKind = "approve" | "apply" | "llm-check";

// GET /api/actions/{kind}: the step a long request on the backend is on (#175).
export interface ServerAction {
  kind: ActionKind;
  title: string;
  status: "running" | "succeeded" | "failed";
  step: string;
  completed: string[];
  percent: number;
  message: string | null;
}

export type ActionView = Pick<ActionProgressProps, "title" | "status" | "detail" | "percent" | "completed">;

export const ACTION_POLL_MS = 400;

function view(action: ServerAction): ActionView {
  const done = action.status !== "running";
  return {
    title: action.title,
    status: action.status,
    detail: done ? action.message ?? (action.status === "succeeded" ? "Done." : action.step) : action.step,
    // Steps take very different times, so no percentage is guessed before success.
    percent: action.status === "succeeded" ? 100 : undefined,
    completed: action.completed,
  };
}

/**
 * Runs one long request and shows the real steps the backend reports for it. A request still
 * running when the page opens (the owner navigated away and back) is followed to its end.
 */
export function useServerAction(kind: ActionKind, { title, firstStep, onFollowedEnd }: {
  title: string;
  firstStep: string;
  // A request this page did not start (it was left while working) has ended.
  onFollowedEnd?: (action: ServerAction) => void;
}) {
  const [shown, setShown] = useState<ActionView | null>(null);
  const [pending, setPending] = useState(false);
  const [following, setFollowing] = useState(false);
  const last = useRef<ServerAction | null>(null);
  // Set synchronously, so a reading that arrives after the request ended is ignored.
  const inFlight = useRef(false);
  const onEnd = useRef(onFollowedEnd);
  onEnd.current = onFollowedEnd;

  const read = useCallback(() => api<ServerAction>(`/actions/${kind}`).catch(() => null), [kind]);

  useEffect(() => {
    let live = true;
    void read().then((action) => {
      // A request this page started meanwhile is followed by its own polling.
      if (!live || inFlight.current || action?.status !== "running") return;
      last.current = action;
      setShown(view(action));
      setFollowing(true);
    });
    return () => { live = false; };
  }, [read]);

  const watching = pending || following;
  useEffect(() => {
    if (!watching) return;
    let live = true;
    let timer: number;
    const poll = async () => {
      const action = await read();
      if (!live) return;
      if (!following && !inFlight.current) return;
      if (following && !action) {
        // Gone (the backend restarted): its outcome is unknown, so the page reads its state again.
        setFollowing(false);
        setShown(null);
        return;
      }
      // While this page's own request runs, only a running action is this one.
      if (action && (following || action.status === "running")) {
        last.current = action;
        setShown(view(action));
        if (following && action.status !== "running") {
          setFollowing(false);
          onEnd.current?.(action);
          return;
        }
      }
      timer = window.setTimeout(poll, ACTION_POLL_MS);
    };
    timer = window.setTimeout(poll, ACTION_POLL_MS);
    return () => { live = false; window.clearTimeout(timer); };
  }, [watching, following, pending, read]);

  const run = useCallback(async <T,>(
    request: () => Promise<T>,
    outcome: { success: string; failure?: (error: unknown) => string; title?: string; firstStep?: string },
  ): Promise<T> => {
    const name = outcome.title ?? title;
    last.current = null;
    inFlight.current = true;
    setPending(true);
    setShown({ title: name, status: "running", detail: outcome.firstStep ?? firstStep, completed: [] });
    const completedSoFar = () => {
      const action = last.current;
      if (!action) return [];
      return action.status === "running" && action.step ? [...action.completed, action.step] : action.completed;
    };
    try {
      const result = await request();
      inFlight.current = false;
      setShown({ title: name, status: "succeeded", detail: outcome.success, percent: 100, completed: completedSoFar() });
      return result;
    } catch (error) {
      inFlight.current = false;
      // Updated by the polling while the request was in flight.
      const action = last.current as ServerAction | null;
      setShown({
        title: name,
        status: "failed",
        detail: outcome.failure?.(error) ?? (error as Error).message,
        completed: action ? action.completed : [],
      });
      throw error;
    } finally {
      inFlight.current = false;
      setPending(false);
    }
  }, [title, firstStep]);

  const clear = useCallback(() => setShown(null), []);
  return { busy: pending || following, view: shown, run, clear };
}
