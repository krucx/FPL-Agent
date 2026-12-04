import type { FixtureGridData } from "./types";

export function FixtureGrid({ grid }: { grid: FixtureGridData }) {
  return (
    <table className="grid" aria-label="Fixture difficulty">
      <thead>
        <tr>
          <th scope="col">Club</th>
          {grid.gameweeks.map((g) => (
            <th scope="col" key={g}>
              GW{g}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {grid.rows.map((r) => (
          <tr key={r.team_id}>
            <th scope="row">{r.team}</th>
            {r.cells.map((c) => (
              <td key={c.gameweek} className={`fx ${c.kind}`} data-kind={c.kind}>
                {c.kind === "blank" ? (
                  <span>Blank</span>
                ) : (
                  c.fixtures.map((f, i) => (
                    <span key={i} className={`d${f.difficulty}`}>
                      {f.opponent} ({f.home ? "H" : "A"})
                    </span>
                  ))
                )}
                {c.kind === "double" && <b className="tag">Double</b>}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
