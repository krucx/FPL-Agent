"""What a Run read from FPL and keeps (#178): its Snapshot and the owner's account.

Data fetches both once. Every later stage and revisit of the Plan, Approval and Apply reads
them back; only the checks before Approval and Apply read FPL again.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any

from fpl_agent.applier import FplAccountReader, cross_check_used_chips
from fpl_agent.chips import UsedChip
from fpl_agent.plan import Team
from fpl_agent.snapshot import Snapshot


@dataclass(frozen=True)
class Account:
    """One read of the owner's signed-in team: squad, captains and the Chips already used."""

    team: Team
    captain: int | None = None
    vice_captain: int | None = None
    used_chips: list[UsedChip] | None = None

    def to_doc(self) -> dict[str, Any]:
        """Everything but the squad, which the checkpoint keeps as `team`."""
        chips = None if self.used_chips is None else [asdict(c) for c in self.used_chips]
        return {"captain": self.captain, "vice_captain": self.vice_captain, "used_chips": chips}

    @classmethod
    def from_doc(cls, team: Team, doc: Mapping[str, Any]) -> Account:
        chips = doc.get("used_chips")
        return cls(
            team,
            doc.get("captain"),
            doc.get("vice_captain"),
            None if chips is None else [UsedChip(**c) for c in chips],
        )


@dataclass(frozen=True)
class RunData:
    snapshot: Snapshot
    team: Team
    # None when the Run's team did not come from a signed-in read.
    account: Account | None = None


def read_signed_account(reader: FplAccountReader, team_id_override: int | None) -> Account:
    signed = reader.my_team(team_id_override)
    team, captain, vice = signed.as_review_team()
    try:
        history = reader.manager_history_chips(signed.entry_id)
    except Exception:  # noqa: BLE001 - the cross-check is optional
        history = None
    return Account(team, captain, vice, cross_check_used_chips(signed, history))
