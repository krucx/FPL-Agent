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
import "./review.css";

export function ReviewPage() {
  const [review, setReview] = useState<Review | null>(null);
  const [players, setPlayers] = useState<SearchPlayer[]>([]);
  const [playersSnapshotTime, setPlayersSnapshotTime] = useState<string | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [approving, setApproving] = useState(false);

  const load = useCallback(() => {
    setError(null);
    api<Review>("/review")
      .then((r) => {
        setReview(r);
        setPlan(r.plan);
      })
      .catch((e: Error) => setError(e.message));
    api<PlayersIndex>("/players").then((index) => { setPlayers(index.players); setPlayersSnapshotTime(index.snapshot_time); }).catch(() => setPlayers([]));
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
        onBack={() => {
          setApproving(false);
        }}
      />
    );
  }
  return (
    <div className="review">
      <h1>Gameweek {review.gameweek} review</h1>
      {review.deadline && <p className="muted">Deadline {new Date(review.deadline).toLocaleString()}</p>}
      {playersSnapshotTime && <p className="muted">Prices as of {new Date(playersSnapshotTime).toLocaleString()}</p>}
      {error && <p role="alert">{error}</p>}
      <h2>Your current team</h2>
      <CurrentTeamView team={review.current_team} players={players} />
      <h2>Fixtures</h2>
      <FixtureGrid grid={review.fixture_grid} />
      <PlanDiff plan={plan} players={players} busy={busy} onEdit={edit} />
      <ChipPanel chips={review.chips} />
      <p>
        <button type="button" className="primary" onClick={() => setApproving(true)}>
          Approve
        </button>
      </p>
    </div>
  );
}
