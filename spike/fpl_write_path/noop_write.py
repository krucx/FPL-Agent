"""The spike's single owner-approved write: re-post the current picks unchanged.

Usage: python3 -m spike.fpl_write_path.noop_write   (needs FPL_NOOP_WRITE_OK=yes)
Refuses to write if the picks differ from EXPECTED (what the owner approved) or the deadline passed.
"""
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

from .picks import picks_payload
from .read_team import BASE, get, team_id
from .session import DotenvFallbackStore, KeychainStore, Session, redact

EXPECTED = [1, 113, 449, 112, 40, 480, 15, 68, 411, 79, 166, 497, 124, 332, 388]  # elements by position
CAPTAIN, VICE = 411, 79


def matches_expected(payload):
    p = payload["picks"]
    return ([x["element"] for x in p] == EXPECTED
            and [x["element"] for x in p if x["is_captain"]] == [CAPTAIN]
            and [x["element"] for x in p if x["is_vice_captain"]] == [VICE])


def main():
    if os.environ.get("FPL_NOOP_WRITE_OK") != "yes":
        sys.exit("set FPL_NOOP_WRITE_OK=yes (owner approval)")
    token = Session(DotenvFallbackStore(KeychainStore())).access_token()
    tid = team_id()
    before = get(f"/my-team/{tid}/", token)
    payload = picks_payload(before)
    nxt = next(e for e in get("/bootstrap-static/", token)["events"] if e["is_next"])
    deadline = datetime.fromisoformat(nxt["deadline_time"].replace("Z", "+00:00"))
    if datetime.now(timezone.utc) >= deadline or not matches_expected(payload):
        sys.exit("ABORT: deadline passed or picks differ from the approved ones; nothing written")
    req = urllib.request.Request(f"{BASE}/my-team/{tid}/", data=json.dumps(payload).encode(), method="POST", headers={
        "X-API-Authorization": f"Bearer {token}", "Content-Type": "application/json", "User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            print("POST status", r.status, redact(r.read().decode())[:300])
    except urllib.error.HTTPError as e:
        print("POST status", e.code, redact(e.read().decode())[:300])
    after = get(f"/my-team/{tid}/", token)
    same = picks_payload(after) == payload and after.get("transfers") == before.get("transfers")
    print("before == after (picks, captain, transfers/bank):", same)


if __name__ == "__main__":
    main()
