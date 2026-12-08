import { useLayoutEffect, useRef } from "react";
import { useLocation, useNavigationType } from "react-router-dom";

const seen = new Set<string>();

/** Report when a screen's shell and its primary view have committed and had a chance to paint. */
export function usePageTiming(page: string | null, ready: boolean) {
  const { key } = useLocation();
  const navigationType = useNavigationType();
  const visit = useRef<{ key: string; page: string | null; start: number; sent: boolean } | null>(null);

  useLayoutEffect(() => {
    const previous = visit.current;
    if (!previous) {
      visit.current = { key, page, start: seen.size ? performance.now() : 0, sent: false };
    } else if (previous.key !== key && !(navigationType === "REPLACE" && (previous.page === page || previous.page === null))) {
      visit.current = { key, page, start: performance.now(), sent: false };
    } else {
      previous.key = key;
      previous.page = page;
    }
    const current = visit.current!;
    if (!page || !ready || current.sent || !navigator.sendBeacon || document.hidden) return;

    let painted = 0;
    const pending = requestAnimationFrame(() => {
      painted = requestAnimationFrame(() => {
        if (document.hidden) return;
        current.sent = true;
        const navigation = seen.has(page) ? "revisit" : "first";
        seen.add(page);
        const duration_ms = performance.now() - current.start;
        navigator.sendBeacon("/api/telemetry/page-timing", new Blob(
          [JSON.stringify({ page, navigation, duration_ms })],
          { type: "application/json" },
        ));
      });
    });
    return () => {
      cancelAnimationFrame(pending);
      cancelAnimationFrame(painted);
    };
  }, [key, navigationType, page, ready]);
}
