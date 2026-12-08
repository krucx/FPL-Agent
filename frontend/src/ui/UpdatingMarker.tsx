import { useEffect, useState } from "react";
import { useUpdating } from "../data/query";
import { Spinner } from "./ActionProgress";
import "./updating-marker.css";

// Shown only when a refresh is slow enough to notice, so a quick one does not flash.
export const UPDATING_DELAY_MS = 150;

// One marker for the whole app: a screen shown from the saved copy while it is read again. It
// floats, so newer data swapping in never moves the page. The live region is always present, so
// screen readers hear the change.
export function UpdatingMarker() {
  const updating = useUpdating();
  const [shown, setShown] = useState(false);
  useEffect(() => {
    if (!updating) { setShown(false); return; }
    const timer = window.setTimeout(() => setShown(true), UPDATING_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [updating]);
  return <div role="status" className="updating-marker" data-shown={shown || undefined}>
    {shown && <><Spinner />Updating…</>}
  </div>;
}
