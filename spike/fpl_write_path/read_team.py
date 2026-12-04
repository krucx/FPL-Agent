"""Read-only: sign in and print a summary of the owner's current team. Team ID comes from FPL_TEAM_ID (env or .env). Usage: python3 -m spike.fpl_write_path.read_team"""
import json
import os
import urllib.request

from .session import DotenvFallbackStore, KeychainStore, Session

BASE = "https://fantasy.premierleague.com/api"


def team_id():
    """FPL_TEAM_ID from the environment, falling back to a simple .env file in the cwd."""
    if os.environ.get("FPL_TEAM_ID"):
        return os.environ["FPL_TEAM_ID"]
    with open(".env") as f:
        for line in f:
            k, _, v = line.strip().partition("=")
            if k == "FPL_TEAM_ID":
                return v
    raise SystemExit("FPL_TEAM_ID not set")


def get(path, token):
    req = urllib.request.Request(BASE + path, headers={"X-API-Authorization": f"Bearer {token}", "User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def summarise(team):
    t = team.get("transfers", {})
    return {
        "picks": len(team.get("picks", [])),
        "bank": t.get("bank"),
        "value": t.get("value"),
        "free_transfers": t.get("limit"),
        "chips": [(c.get("name"), c.get("status_for_entry")) for c in team.get("chips", [])],
        "selling_prices_present": all("selling_price" in p for p in team.get("picks", [])),
    }


if __name__ == "__main__":
    token = Session(DotenvFallbackStore(KeychainStore())).access_token()
    print(json.dumps(summarise(get(f"/my-team/{team_id()}/", token)), indent=1))
