import { useCallback, useEffect, useSyncExternalStore } from "react";
import { ApiError, api } from "../api";

/**
 * The one client data layer (#179). Every screen reads the backend's GET endpoints through it,
 * keyed by their API path. A screen seen before renders its saved copy at once and is refreshed
 * quietly (stale-while-revalidate); newer data swaps in place. Mutations write their answer here
 * and invalidate exactly the reads they change (`afterMutation`). Actions that must not act on
 * stale data read the server again first (`fetchFresh`).
 *
 * Invalidation rules, each tested:
 * - every mount and every invalidation refetches; a polled read refetches on its interval;
 * - a mutation's answer replaces the saved copy, and any refresh started before it is ignored;
 * - a 4xx answer replaces the saved copy (the server said what is true now); a network or 5xx
 *   failure keeps it, because it says nothing about the data.
 */

export interface QueryState<T> {
  data: T | undefined;
  error: Error | undefined;
  /** A visible refresh of data already on screen (not a background poll). */
  updating: boolean;
}

interface Entry {
  state: QueryState<unknown>;
  // Bumped by every write; a response from an older version is dropped.
  version: number;
  inflight: { version: number; promise: Promise<unknown> } | null;
  mounted: number;
  listeners: Set<() => void>;
}

const entries = new Map<string, Entry>();
const anyListeners = new Set<() => void>();
const EMPTY: QueryState<never> = { data: undefined, error: undefined, updating: false };

function entry(path: string): Entry {
  let found = entries.get(path);
  if (!found) {
    found = { state: EMPTY, version: 0, inflight: null, mounted: 0, listeners: new Set() };
    entries.set(path, found);
  }
  return found;
}

// Writes go to the entry object itself, so a reply that lands after `resetQueries` is dropped.
function update(found: Entry, patch: Partial<QueryState<unknown>>) {
  found.state = { ...found.state, ...patch };
  found.listeners.forEach((listener) => listener());
  anyListeners.forEach((listener) => listener());
}

function load<T>(path: string, { quiet = false, force = false } = {}): Promise<T> {
  const found = entry(path);
  if (!force && found.inflight?.version === found.version) {
    if (!quiet && found.state.data !== undefined && !found.state.updating) update(found, { updating: true });
    return found.inflight.promise as Promise<T>;
  }
  // A forced read supersedes any read already in flight.
  if (force && found.inflight) found.version++;
  const version = found.version;
  if (!quiet && found.state.data !== undefined) update(found, { updating: true });
  const promise = api<T>(path).then(
    (data) => {
      if (found.version === version) {
        found.version++;
        update(found, { data, error: undefined, updating: false });
      }
      return data;
    },
    (error: Error) => {
      if (found.version === version) {
        const answered = error instanceof ApiError && error.status < 500;
        update(found, answered ? { data: undefined, error, updating: false } : { error, updating: false });
      }
      throw error;
    },
  ).finally(() => {
    if (found.inflight?.promise === promise) found.inflight = null;
    if (found.state.updating && !found.inflight) update(found, { updating: false });
  });
  found.inflight = { version, promise };
  return promise;
}

/** Read `path` from the cache and refresh it quietly. `null` reads nothing. */
export function useQuery<T>(path: string | null, { poll }: { poll?: number } = {}) {
  const subscribe = useCallback((listener: () => void) => {
    if (path === null) return () => undefined;
    const found = entry(path);
    found.listeners.add(listener);
    return () => { found.listeners.delete(listener); };
  }, [path]);
  const state = useSyncExternalStore(subscribe, () => (path === null ? EMPTY : entry(path).state)) as QueryState<T>;

  useEffect(() => {
    if (path === null) return;
    const found = entry(path);
    found.mounted++;
    load(path).catch(() => undefined);
    return () => { found.mounted--; };
  }, [path]);

  useEffect(() => {
    if (path === null || !poll) return;
    const timer = window.setInterval(() => { load(path, { quiet: true }).catch(() => undefined); }, poll);
    return () => window.clearInterval(timer);
  }, [path, poll]);

  const refresh = useCallback(() => (path === null ? Promise.resolve(undefined) : load<T>(path, { force: true })), [path]);
  return { ...state, refresh };
}

/** True while any screen on show is refreshing data it already shows. */
export function useUpdating(): boolean {
  return useSyncExternalStore(
    (listener) => { anyListeners.add(listener); return () => { anyListeners.delete(listener); }; },
    () => [...entries.values()].some((found) => found.mounted > 0 && found.state.updating),
  );
}

/** Read the server now, skipping the cache, and keep the answer. For checks before an action. */
export function fetchFresh<T>(path: string): Promise<T> {
  return load<T>(path, { quiet: true, force: true });
}

/**
 * Before an action: read `path` from the server and say whether it still matches what the owner
 * saw. Either way the newer answer is kept, so the screen shows it.
 */
export async function stillCurrent<T>(path: string, same: (fresh: T) => boolean): Promise<boolean> {
  return same(await fetchFresh<T>(path));
}

export const RUN_CHANGED = "This Run changed since this page was shown, so nothing was done. Its latest state is shown: check it, then try again.";

/** Continue, Retry and similar Run actions: is the Run still where the owner saw it? */
export function runStillAt(shown: { run_id: string; status: string; stages?: Record<string, string> | null }): Promise<boolean> {
  return stillCurrent<typeof shown>("/runs/latest", (fresh) => fresh.run_id === shown.run_id && fresh.status === shown.status
    && JSON.stringify(fresh.stages ?? null) === JSON.stringify(shown.stages ?? null));
}

/** The cached copy, if any. */
export function getQueryData<T>(path: string): T | undefined {
  return entries.get(path)?.state.data as T | undefined;
}

/** Store a mutation's answer as the current data; a refresh started before it is dropped. */
export function setQueryData<T>(path: string, data: T | ((current: T | undefined) => T | undefined)) {
  const found = entry(path);
  found.version++;
  found.inflight = null;
  const next = typeof data === "function" ? (data as (current: T | undefined) => T | undefined)(found.state.data as T | undefined) : data;
  update(found, { data: next, error: undefined, updating: false });
}

// "/runs*" matches "/runs", "/runs/latest" and "/runs?limit=500"; other patterns are exact.
function matches(pattern: string, path: string): boolean {
  if (!pattern.endsWith("*")) return pattern === path;
  const prefix = pattern.slice(0, -1);
  return path === prefix || (path.startsWith(prefix) && "/?".includes(path[prefix.length]!));
}

/** Mark matching reads out of date: those on screen refetch now, the rest on their next mount. */
export function invalidate(patterns: readonly string[]): Promise<unknown> {
  const refetches: Promise<unknown>[] = [];
  for (const [path, found] of entries) {
    if (!patterns.some((pattern) => matches(pattern, path))) continue;
    found.version++;
    found.inflight = null;
    // The action that caused it shows its own progress, so these refetches are quiet.
    if (found.mounted > 0) refetches.push(load(path, { quiet: true }).catch(() => undefined));
  }
  return Promise.all(refetches);
}

// Which reads each owner action changes, beyond the answer the action itself returns (the
// caller stores that with `setQueryData`). Polled reads (progress, notifications) are listed so
// they catch up at once instead of on their next tick.
const AFFECTS = {
  // A new Strategy makes Swipes and the Plan stale and can withdraw an Approval.
  strategy: ["/runs*", "/review", "/apply", "/workflow/progress"],
  // A Swipe on a finished Plan reopens it, which builds a new Plan and withdraws Approval.
  swipes: ["/runs*", "/review", "/apply", "/workflow/progress"],
  // Continue, Start, Retry and the Prior Retrospective move the Run and can produce a new Plan.
  continue: ["/runs*", "/review", "/workflow/progress"],
  // The edited Plan itself is written by the caller; a new revision withdraws the Approval.
  planEdit: ["/runs*", "/apply"],
  // Both answer with the Apply state.
  approve: ["/runs*", "/workflow/progress", "/workflow/notifications"],
  apply: ["/runs*", "/workflow/progress", "/workflow/notifications"],
  retrospective: ["/retrospectives*", "/workflow/notifications"],
  // "Apply Lessons" is shown with the Retrospective's Lessons too.
  settings: ["/retrospectives"],
} as const;

export type Mutation = keyof typeof AFFECTS;

export function afterMutation(mutation: Mutation): Promise<unknown> {
  return invalidate(AFFECTS[mutation]);
}

/** Forget everything (tests, and the hooks they used before this layer). */
export function resetQueries() {
  const listeners = [...entries.values()].flatMap((found) => [...found.listeners]);
  entries.clear();
  listeners.forEach((listener) => listener());
  anyListeners.forEach((listener) => listener());
}
