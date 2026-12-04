"""Read-only: sign in and print a summary of the owner's current team. Usage: python3 -m spike.fpl_write_path.read_team <team_id>"""
import json
import sys
import urllib.request

from .session import KeychainStore, Session

BASE = "https://fantasy.premierleague.com/api"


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
    token = Session(KeychainStore()).access_token()
    print(json.dumps(summarise(get(f"/my-team/{sys.argv[1]}/", token)), indent=1))
