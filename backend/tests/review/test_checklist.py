from fpl_agent.review.checklist import build_checklist


def test_checklist_steps_name_each_change_in_order():
    plan = {
        "transfers": [
            {"out": {"name": "Saka", "price": 100}, "in": {"name": "Palmer", "price": 105}}
        ],
        "hit_cost": 4,
        "captain": {"name": "Haaland"},
        "vice_captain": {"name": "Salah"},
        "bench": [{"name": "A"}, {"name": "B"}, {"name": "C"}, {"name": "D"}],
    }
    c = build_checklist(plan)
    texts = [s["text"] for s in c["steps"]]
    assert texts[0].startswith("Open")
    assert "Saka" in texts[1] and "Palmer" in texts[1] and "10.5m" in texts[1]
    assert any("4-point hit" in t for t in texts)
    assert any("Haaland" in t and "Salah" in t for t in texts)
    assert any("A, B, C, D" in t for t in texts)
    assert c["fpl_url"].startswith("https://fantasy.premierleague.com/")


def test_checklist_without_transfers_skips_the_transfer_steps():
    plan = {
        "transfers": [],
        "hit_cost": 0,
        "captain": {"name": "H"},
        "vice_captain": {"name": "S"},
        "bench": [],
    }
    texts = [s["text"] for s in build_checklist(plan)["steps"]]
    assert not any("transfer" in t.lower() and "Confirm" in t for t in texts)
