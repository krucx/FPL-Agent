import { useEffect, useState } from "react";
import { api } from "../api";
import { ImageWarmupStatus } from "../ui/ImageWarmupStatus";
import type { Player } from "../players/search";
import type { Options } from "./types";
import { RunPanel } from "./RunPanel";

export function RunPage() {
  const [players, setPlayers] = useState<Player[]>([]);
  const [options, setOptions] = useState<Options>({ gameweek: null, positions: [] });
  useEffect(() => {
    api<{ players: Player[] }>("/players").then((index) => setPlayers(index.players)).catch(() => setPlayers([]));
    api<Options>("/preferences/options").then(setOptions).catch(() => undefined);
  }, []);
  const byId = new Map(players.map((player) => [player.id, `${player.web_name} (${player.club_code})`]));
  return <section className="panel"><p className="eyebrow">THIS GAMEWEEK</p><h1>Recommendation run</h1><p>Start a Run using your saved Preferences.</p><ImageWarmupStatus /><RunPanel pollMs={2000} playerLabel={(id) => byId.get(id) ?? `player ${id}`} positions={options.positions} /></section>;
}
