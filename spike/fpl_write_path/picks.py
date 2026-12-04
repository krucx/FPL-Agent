"""Build the picks-save body from the current team, unchanged (the spike's no-op write)."""


def picks_payload(team):
    return {"chip": None, "picks": [
        {k: p[k] for k in ("element", "position", "is_captain", "is_vice_captain")}
        for p in team["picks"]
    ]}
