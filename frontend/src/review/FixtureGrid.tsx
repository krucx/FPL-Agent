import type { FixtureGridData } from "./types";

export function FixtureGrid({ grid }: { grid: FixtureGridData }) {
  return (
    <div className="fixture-grid-wrap" role="region" aria-label="Fixture difficulty" tabIndex={0}><table className="grid" aria-label="Fixture difficulty">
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
                <span className="blank-label">Blank</span>
                ) : (
                  c.fixtures.map((f, i) => (
                    <span key={i} className={`fixture-difficulty difficulty-${f.difficulty}`}>
                      {f.opponent} ({f.home ? "H" : "A"}) <b aria-label={`difficulty ${f.difficulty}`}>{f.difficulty}</b>
                    </span>
                  ))
                )}
                {c.kind === "double" && <b className="tag">Double</b>}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table></div>
  );
}
