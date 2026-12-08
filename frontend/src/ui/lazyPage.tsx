import { useEffect, useState, type ComponentType } from "react";

/**
 * A page loaded from its own chunk the first time it is shown (#182). Unlike React.lazy it does
 * not suspend: React holds a revealed Suspense boundary back for its throttle (about 300 ms),
 * which made a direct Settings load slower than loading the page with the main bundle.
 * `preload` fetches the chunk ahead, for example once the first screen is idle.
 */
export function lazyPage(load: () => Promise<ComponentType>) {
  let loaded: ComponentType | undefined;
  let pending: Promise<ComponentType> | undefined;
  const preload = () => (pending ??= load().then(
    (page) => (loaded = page),
    (error: unknown) => { pending = undefined; throw error; }, // a later visit tries again
  ));
  function LazyPage() {
    const [Page, setPage] = useState<ComponentType | undefined>(() => loaded);
    useEffect(() => {
      if (Page) return;
      let current = true;
      void preload().then((page) => { if (current) setPage(() => page); });
      return () => { current = false; };
    }, [Page]);
    return Page ? <Page /> : <p className="hint" role="status">Loading…</p>;
  }
  return Object.assign(LazyPage, { preload });
}
