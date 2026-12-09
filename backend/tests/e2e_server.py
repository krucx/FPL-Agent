"""Start the real app on localhost for the browser test: recorded-shape data, no network.

Usage: python e2e_server.py DATA_DIR FRONTEND_DIST PORT
Writes a Snapshot and team.json into DATA_DIR, then serves the API and the built page.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "workflow"))

import uvicorn
from wf_support import NO_OPINION, reply, router_factory

from e2e_retro import finished_gameweeks
from fpl_agent.api import create_app
from fpl_agent.applier import FplAccountReader, MissingCredentials
from fpl_agent.shadow import DisabledOddsSource
from fpl_agent.snapshot import SnapshotStore
from fpl_agent.workflow import graph
from fpl_agent.workflow.service import WorkflowService, team_file
from plan_helpers import OWNED_IDS, TAKEN, owned_players, player, snapshot, universe

E2E_EXPLANATION = {
    "summary": "Bring in the strongest projected midfielder for this Gameweek.",
    "risks": ["He carries a knock."],
}


def accept_the_star() -> None:
    with_reactions = graph._with_reactions

    def accepted(snap, state, prefs):
        rules = with_reactions(snap, state, prefs)
        return {**rules, "accepted": sorted({*rules.get("accepted", []), 99})}

    graph._with_reactions = accepted


def main(data_dir: Path, dist: Path, port: int, *, final_prior: bool = False) -> None:
    star = player(99, 3, 4, ppg=9.0, status="d", chance_of_playing_next_round=75, news="Knock")
    players = owned_players(universe()) + [star]
    SnapshotStore(data_dir).save(snapshot(players))
    by_id = {p["id"]: p for p in players}
    team = {
        "bank": 0,
        "free_transfers": 1,
        "players": [{"id": i, "selling_price": by_id[i]["now_cost"]} for i in OWNED_IDS],
    }
    (data_dir / "team.json").write_text(json.dumps(team))
    # Only players the owner Accepted or super-liked can be bought (#196): the owner has
    # accepted the outstanding forward, so every Run in this server's data may buy him.
    accept_the_star()
    now = lambda: TAKEN.replace(hour=12)  # noqa: E731
    # The Plan exists only after a Run: finish one for this Gameweek before serving.
    seed = WorkflowService(
        data_dir,
        fetch_snapshot=lambda: snapshot(players),
        fetch_team=team_file(data_dir / "team.json"),
        odds_source=DisabledOddsSource(),
        router_factory=router_factory([reply(NO_OPINION), reply(E2E_EXPLANATION)]),
        background=False,
        review_swipes=False,
        review_strategy=False,
        now=now,
    )
    seed.start_run()
    seed.workflow.close()
    # The browser test starts a complete local Recommendation Run against this recorded Snapshot.
    fake_router = router_factory([reply(NO_OPINION), reply(E2E_EXPLANATION)])

    class EmptyTokenStore:
        def get(self):
            raise MissingCredentials("E2E uses team.json")

        def set(self, _token):
            raise AssertionError("E2E must not persist credentials")

    reader = FplAccountReader(EmptyTokenStore())

    def fetch_snapshot():
        current = snapshot(players)
        if final_prior:
            previous = next(
                e for e in current.bootstrap["events"] if e["id"] == current.gameweek - 1
            )
            previous.update(finished=True, data_checked=True)
        return current

    app = create_app(
        data_dir,
        frontend_dist=dist,
        account_reader=reader,
        run_team=team_file(data_dir / "team.json"),
        fetch_snapshot=fetch_snapshot,
        router_factory=fake_router,
        review_swipes=False,
        now=now,
        retrospectives=finished_gameweeks(data_dir, players),
    )
    uvicorn.run(app, host="127.0.0.1", port=port)


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        int(sys.argv[3]),
        final_prior="--final-prior" in sys.argv[4:],
    )
