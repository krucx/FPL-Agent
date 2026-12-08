import { useEffect, useState } from "react";
import { useQuery } from "../data/query";
import { ProgressIndicator, type ProgressInfo } from "./ProgressIndicator";

// Image status does not block the Plan or Run: a failed read leaves it hidden.
export function ImageWarmupStatus() {
  const [running, setRunning] = useState(false);
  const progress = useQuery<ProgressInfo>("/images/warmup", { poll: running ? 1000 : 5000 }).data;
  useEffect(() => setRunning(progress?.state === "running"), [progress?.state]);
  return progress?.state === "running" ? <ProgressIndicator progress={progress} /> : null;
}
