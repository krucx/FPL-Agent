import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { ChipPanel } from "../chips/ChipPanel";
import { ApproveScreen } from "./ApproveScreen";
import { FixtureGrid } from "./FixtureGrid";
import { CurrentTeamView } from "./Pitch";
import { PlanDiff, type EditBody } from "./PlanDiff";
import type { Plan, Review } from "./types";
import type { Player as SearchPlayer } from "../players/search";
import type { PlayersIndex } from "../preferences/types";
import type { Options } from "../preferences/types";
import { RunPanel } from "../preferences/RunPanel";
import { CollapsibleSection } from "../ui/CollapsibleSection";
import "./review.css";

export function ReviewPage() {
  const [review, setReview] = useState<Review | null>(null);
  const [players, setPlayers] = useState<SearchPlayer[]>([]);
  const [playersSnapshotTime, setPlayersSnapshotTime] = useState<string | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [approving, setApproving] = useState(false);
  const [options, setOptions] = useState<Options>({ gameweek: null, positions: [] });
  const [latestRun, setLatestRun] = useState<{ approved?: boolean; status?: string } | null>(null);

  const load = useCallback(() => {
    setError(null);
    api<Review>("/review")
      .then((r) => {
        setReview(r);
        setPlan(r.plan);
      })
      .catch((e: Error) => setError(e.message));
    api<PlayersIndex>("/players").then((index) => { setPlayers(index.players); setPlayersSnapshotTime(index.snapshot_time); }).catch(() => setPlayers([]));
    api<Options>("/preferences/options").then(setOptions).catch(() => undefined);
    api<{ approved?: boolean; status?: string }>("/runs/latest").then(setLatestRun).catch(() => setLatestRun(null));
  }, []);
  useEffect(load, [load]);

  async function edit(body: EditBody) {
    if (!plan) return;
    setBusy(true);
    setError(null);
    try {
      setPlan(await api<Plan>(`/plans/${plan.id}/edit`, { method: "POST", body }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (error && !review) {
    return (
      <p role="alert">
        Could not load the review: {error}{" "}
        <button type="button" onClick={load}>
          Retry
        </button>
      </p>
    );
  }
  if (!review || !plan) return <p role="status">Loading…</p>;

  if (approving) {
    return (
      <ApproveScreen
        plan={plan}
        chip={review.chips.recommended}
        dryRun={review.dry_run}
        transfersWriteVerified={review.transfers_write_verified}
        onUpdatedPlan={(updated) => {
          setPlan(updated);
          setApproving(false);
        }}
        onBack={() => setApproving(false)}
      />
    );
  }
  return (
    <div className="review">
      <header className="gw-header"><div><p className="eyebrow">THIS GAMEWEEK</p><h1>Gameweek {review.gameweek}</h1>
        {review.deadline && <p className="muted">Deadline {new Date(review.deadline).toLocaleString()}</p>}</div>
        <span className="run-status">Plan ready</span></header>
      <nav className="gw-steps" aria-label="Gameweek steps">
        <a href="/swipe">1 <span>Shortlist</span></a>
        <button type="button" aria-current="step">2 <span>Plan</span></button>
        <button type="button" onClick={() => setApproving(true)}>3 <span>Approve</span></button>
      </nav>
      <RunPanel pollMs={2000} playerLabel={(id) => players.find((p) => p.id === id)?.web_name ?? `player ${id}`} positions={options.positions} onComplete={load} showExplanation={false} />
      {playersSnapshotTime && <p className="muted">Prices as of {new Date(playersSnapshotTime).toLocaleString()}</p>}
      {error && <p role="alert">{error}</p>}
      <CollapsibleSection id="team-comparison" title="Your current team" defaultOpen>
        <CurrentTeamView team={review.current_team} players={players} />
      </CollapsibleSection>
      <CollapsibleSection id="fixtures" title="Fixtures" defaultOpen={false}>
        <FixtureGrid grid={review.fixture_grid} />
      </CollapsibleSection>
      <PlanDiff plan={plan} players={players} busy={busy} onEdit={edit} />
      {review.chips.warnings.length > 0 && <div role="alert" className="warnings"><ul>{review.chips.warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul></div>}
      <CollapsibleSection id="chip-advice" title="Chip advice" defaultOpen={false}>
        <ChipPanel chips={review.chips} showWarnings={false} />
      </CollapsibleSection>
      {!latestRun?.approved && <a className="button-secondary back-shortlist" href="/swipe">Back to Shortlist</a>}
      <p>
        <button type="button" className="primary" onClick={() => setApproving(true)}>
          Approve
        </button>
      </p>
    </div>
  );
}
