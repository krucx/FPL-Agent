import { useEffect, useState } from "react";
import { api } from "../api";
import { ProgressIndicator, type ProgressInfo } from "./ProgressIndicator";

export function ImageWarmupStatus() {
  const [progress, setProgress] = useState<ProgressInfo | null>(null);
  useEffect(() => {
    let timer: number;
    let cancelled = false;
    const poll = async () => {
      try {
        const current = await api<ProgressInfo>("/images/warmup");
        if (cancelled) return;
        setProgress(current);
        timer = window.setTimeout(poll, current.state === "running" ? 1000 : 5000);
      } catch { /* image status does not block the Plan or Run */ }
    };
    void poll();
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, []);
  return progress?.state === "running" ? <ProgressIndicator progress={progress} /> : null;
}
