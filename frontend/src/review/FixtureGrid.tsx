import { useEffect, useRef, useState } from "react";
import type { Player } from "../players/search";
import { clubAccents } from "../ui/clubs";
import type { FixtureGridData } from "./types";

function ClubLabel({ shortName, badgeUrl }: { shortName: string; badgeUrl?: string | null }) {
  const [failed, setFailed] = useState(false);
  const localBadge = badgeUrl?.trim().startsWith("/assets/clubs/") && !failed;
  const accent = (clubAccents as Record<string, string>)[shortName] ?? "var(--primary)";

  return (
    <span className="fixture-club">
      {localBadge ? (
        <>
          <img src={badgeUrl!} alt="" width="22" height="22" loading="lazy" decoding="async" onError={() => setFailed(true)} />
          <span>{shortName}</span>
        </>
      ) : (
        <span className="fixture-badge-fallback" style={{ "--fixture-club-accent": accent } as React.CSSProperties}>{shortName}</span>
      )}
    </span>
  );
}

export function FixtureGrid({ grid, players }: { grid: FixtureGridData; players: Player[] }) {
  const badgeByClub = new Map(players.map((player) => [player.club_code, player.badge_url]));
  const wrapRef = useRef<HTMLDivElement>(null);
  const [overflows, setOverflows] = useState(false);

  useEffect(() => {
    const element = wrapRef.current;
    if (!element) return;
    const measure = () => setOverflows(element.scrollWidth > element.clientWidth + 1);
    measure();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    observer?.observe(element);
    window.addEventListener("resize", measure);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [grid.gameweeks.length, grid.rows.length]);

  return (
    <div
      ref={wrapRef}
      className="fixture-grid-wrap"
      role="region"
      aria-label="Fixture difficulty"
      aria-describedby="fixture-grid-scroll-hint"
      tabIndex={0}
      onKeyDown={(event) => {
        if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
          event.preventDefault();
          event.currentTarget.scrollLeft += event.key === "ArrowRight" ? 80 : -80;
        }
      }}
    >
      <p id="fixture-grid-scroll-hint" className="fixture-scroll-hint" hidden={!overflows}>Scroll sideways or use ← / → to see all Gameweeks</p>
      <table className="grid" aria-label="Fixture difficulty">
        <colgroup>
          <col className="fixture-club-column" />
          {grid.gameweeks.map((gameweek) => <col key={gameweek} />)}
        </colgroup>
        <thead>
          <tr>
            <th scope="col">Club</th>
            {grid.gameweeks.map((g) => <th scope="col" key={g}>GW{g}</th>)}
          </tr>
        </thead>
        <tbody>
          {grid.rows.map((r) => (
            <tr key={r.team_id}>
              <th scope="row"><ClubLabel shortName={r.team} badgeUrl={badgeByClub.get(r.team)} /></th>
              {r.cells.map((c) => (
                <td key={c.gameweek} className={`fx ${c.kind}`} data-kind={c.kind}>
                  {c.kind === "blank" ? (
                    <span className="blank-label">Blank</span>
                  ) : (
                    c.fixtures.map((f, i) => (
                      <span key={i} className={`fixture-difficulty difficulty-${f.difficulty}`}>
                        <ClubLabel shortName={f.opponent} badgeUrl={badgeByClub.get(f.opponent)} />
                        <span>({f.home ? "H" : "A"})</span>
                        <b aria-label={`difficulty ${f.difficulty}`}>{f.difficulty}</b>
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
    </div>
  );
}
