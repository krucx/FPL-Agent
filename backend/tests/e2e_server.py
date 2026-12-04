"""Start the real app on localhost for the browser test: recorded-shape data, no network.

Usage: python e2e_server.py DATA_DIR FRONTEND_DIST PORT
Writes a Snapshot and team.json into DATA_DIR, then serves the API and the built page.
"""

import json
import sys
from pathlib import Path

import uvicorn

from fpl_agent.api import create_app
from fpl_agent.snapshot import SnapshotStore
from plan_helpers import OWNED_IDS, owned_players, player, snapshot, universe


def main(data_dir: Path, dist: Path, port: int) -> None:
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
    uvicorn.run(create_app(data_dir, frontend_dist=dist), host="127.0.0.1", port=port)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]))
