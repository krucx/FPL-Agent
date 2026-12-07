// The Plan's net points against the no-transfer baseline, both scored from final FPL results.
type Team = { net_points: number; source: "fpl" | "replay"; hit_cost: number; chip: string | null };
export type BaselineDoc =
  | { available: true; plan: Team; baseline: Team; delta: number; result: "win" | "tie" | "loss"; chip_effect: { label: string; points: number } | null; fallbacks: string[] }
  | { available: false; reason: string };

const RESULT = { win: "Gained", tie: "Tied", loss: "Lost" } as const;
const signed = (n: number) => (n > 0 ? `+${n}` : n < 0 ? `−${-n}` : "0");

function detail(team: Team) {
  return [team.hit_cost ? `${team.hit_cost}-point hit` : "No hit", team.chip ?? "No chip"].join(" · ");
}

export function BaselineComparison({ comparison }: { comparison: BaselineDoc }) {
  if (!comparison.available) return <section className="baseline-comparison"><h3>Against the no-transfer baseline</h3><p>Comparison unavailable: {comparison.reason}</p></section>;
  const { plan, baseline, delta, result, chip_effect: chip, fallbacks } = comparison;
  return <section className="baseline-comparison">
    <h3>Against the no-transfer baseline</h3>
    <div role="group" aria-label="Net points against the no-transfer baseline"><dl className="retro-metrics">
      <div><dt>{plan.source === "fpl" ? "Plan (FPL result)" : "Plan (replay)"}</dt><dd>{plan.net_points}<span className="metric-detail"> net · {detail(plan)}</span></dd></div>
      <div><dt>No transfers (replay)</dt><dd>{baseline.net_points}<span className="metric-detail"> net · {detail(baseline)}</span></dd></div>
      <div><dt>Difference</dt><dd><span className={delta > 0 ? "delta-positive" : ""}>{signed(delta)}</span><span className="metric-detail"> · {RESULT[result]} {Math.abs(delta)} point{Math.abs(delta) === 1 ? "" : "s"}</span></dd></div>
    </dl></div>
    {plan.source === "replay" && <p className="metric-detail">Scored on final results; not your FPL result. The baseline keeps the pre-Run squad with the Plan&apos;s captain and bench.</p>}
    {chip && <p>{chip.label}: {chip.points}, already part of the difference.</p>}
    {fallbacks.length > 0 && <><p className="metric-detail">Where the Plan picked a player the baseline does not own:</p><ul className="baseline-fallbacks">{fallbacks.map((line) => <li key={line}>{line}</li>)}</ul></>}
    <p className="metric-detail">One Gameweek&apos;s observed result, not proof that one choice is better.</p>
  </section>;
}
