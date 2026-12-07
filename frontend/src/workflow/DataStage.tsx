import { useEffect, useState } from "react";
import { api } from "../api";
import { RunHistory } from "../history/RunHistory";
import { RunPanel } from "../preferences/RunPanel";
import type { PlayersIndex, Position } from "../preferences/types";
import { CollapsibleSection } from "../ui/CollapsibleSection";
import { ImageWarmupStatus } from "../ui/ImageWarmupStatus";

export function DataStage({ gameweek, positions, onRunStart, onComplete }: { gameweek: number | null; positions: Position[]; onRunStart: () => void; onComplete: () => void }) {
  const [index, setIndex] = useState<PlayersIndex | null>(null);
  useEffect(() => { void api<PlayersIndex>("/players").then(setIndex).catch(() => undefined); }, []);
  const label = (id: number) => index?.players.find((player) => player.id === id)?.web_name ?? `player ${id}`;
  return <>
    <ImageWarmupStatus />
    {index?.snapshot_time && <p className="muted">Prices as of {new Date(index.snapshot_time).toLocaleString()}</p>}
    <RunPanel pollMs={2000} playerLabel={label} positions={positions} planGameweek={gameweek ?? undefined} onRunStart={onRunStart} onComplete={onComplete} />
    {gameweek !== null && <CollapsibleSection id="gameweek-runs" title="Saved Runs" defaultOpen={false}><RunHistory gameweek={gameweek} /></CollapsibleSection>}
  </>;
}
