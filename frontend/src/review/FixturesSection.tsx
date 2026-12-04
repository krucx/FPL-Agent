import { CollapsibleSection } from "../ui/CollapsibleSection";
import type { Player } from "../players/search";
import { FixtureGrid } from "./FixtureGrid";
import type { FixtureGridData } from "./types";

export function FixturesSection({ grid, players }: { grid: FixtureGridData; players: Player[] }) {
  const summary = `${grid.gameweeks.length} Gameweeks · ${grid.rows.length} ${grid.rows.length === 1 ? "club" : "clubs"}`;
  return (
    <CollapsibleSection id="fixtures" title="Fixtures" defaultOpen={false} summary={summary}>
      <FixtureGrid grid={grid} players={players} />
    </CollapsibleSection>
  );
}
