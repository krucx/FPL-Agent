"""The only module that signs in to, reads private team data from, or writes to FPL."""

from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

import httpx
from opentelemetry import trace

from fpl_agent.chips.model import TRANSFER_CHIPS, label
from fpl_agent.plan import OwnedPlayer, Team

AUTHORITY = os.getenv("FPL_OIDC_AUTHORITY", "https://account.premierleague.com/as")
CLIENT_ID = os.getenv("FPL_OIDC_CLIENT_ID", "bfcbaf69-aade-4c1b-8f00-c1cb8a193030")
LEGACY_KEYCHAIN_SERVICE = "fpl-agent"  # retired; only `make fpl-login` deletes it
CREDENTIAL_ACCOUNT = "fpl-oidc-refresh-token"
FPL_API = "https://fantasy.premierleague.com/api"
LOGIN_HINT = "run `make fpl-login`"
TOKEN_LOCK_PATH = Path(
    os.getenv("FPL_AGENT_TOKEN_LOCK", "~/Library/Application Support/fpl-agent/token.lock")
).expanduser()
TOKEN_SAFETY_MARGIN = 60
TOKEN_RETRY_DELAYS = (0.1, 0.3)
_token_mutex = threading.Lock()
_access_token_cache: dict[tuple[str, str, object], tuple[object, str, float]] = {}
log = logging.getLogger(__name__)
# A chip FPL shows for this Gameweek: "active" until the Deadline, then "played".
CHIP_USED_STATUSES = frozenset({"active", "played"})
REFUSAL_REASON_LIMIT = 200


@contextmanager
def _token_file_lock(path: Path = TOKEN_LOCK_PATH) -> Iterator[None]:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def configured_team_id_override() -> int | None:
    value = os.getenv("FPL_TEAM_ID")
    if not value:
        return None
    if not value.isdigit() or int(value) < 1:
        raise ValueError("FPL_TEAM_ID must be a positive team id")
    return int(value)


class ApplyError(RuntimeError):
    """A signed-in operation failed; callers should show the manual fallback."""


class InvalidGrant(ApplyError):
    """The owner must import a fresh browser session through make fpl-login."""


class MissingCredentials(ApplyError):
    """There is no credential file, so a caller may use its documented local fallback."""


# The owner must sign in again; trying again with the same sign-in cannot work.
SIGN_IN_ERRORS = (MissingCredentials, InvalidGrant)


class TokenStore(Protocol):
    def get(self) -> str: ...

    def set(self, token: str) -> None: ...


class SecretFileTokenStore:
    """The credential file is the only token store, for the native app and for containers.

    It lives in a private directory (0700, file 0600) that containers bind-mount, so one atomic
    replace and one lock file beside it serve every process.
    """

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.cache_key = ("secret-file", str(self.path.resolve()), CREDENTIAL_ACCOUNT)
        self.lock_path = self.path.with_name(self.path.name + ".lock")

    def get(self) -> str:
        try:
            token = self.path.read_text(encoding="utf-8").strip()
        except OSError as error:
            raise MissingCredentials("FPL sign-in is missing; " + LOGIN_HINT) from error
        if not token:
            raise MissingCredentials("FPL sign-in is missing; " + LOGIN_HINT)
        return token

    def set(self, token: str) -> None:
        temp_name = ""
        try:
            fd, temp_name = tempfile.mkstemp(dir=self.path.parent, prefix=".fpl-token.")
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                file.write(token)
                file.flush()
                os.fsync(file.fileno())
            os.chmod(temp_name, 0o600)
            os.replace(temp_name, self.path)
        except OSError as error:
            raise ApplyError("FPL sign-in could not be saved to the credential file") from error
        finally:
            if temp_name:
                Path(temp_name).unlink(missing_ok=True)


def credential_file_path() -> Path:
    """The configured credential file, else ~/.config/fpl-agent/refresh-token."""
    configured = os.getenv("FPL_CREDENTIAL_FILE")
    if configured:
        return Path(configured)
    return Path.home() / ".config" / "fpl-agent" / "refresh-token"


def default_token_store() -> TokenStore:
    return SecretFileTokenStore(credential_file_path())


def login_token_store() -> TokenStore:
    """Create the private credential directory and file when missing."""
    path = credential_file_path()
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not path.exists():
            path.touch(mode=0o600)
    except OSError as error:
        raise ApplyError(f"credential file could not be created: {error}") from error
    return SecretFileTokenStore(path)


def remove_legacy_keychain_item() -> bool:
    """Delete the retired Keychain copy once, so no stale refresh token is left behind."""
    try:
        result = subprocess.run(
            [
                "security",
                "delete-generic-password",
                "-s",
                LEGACY_KEYCHAIN_SERVICE,
                "-a",
                CREDENTIAL_ACCOUNT,
            ],
            capture_output=True,
            text=True,
        )
    except OSError:
        return False
    return result.returncode == 0


def oidc_credentials_from_clipboard(value: str) -> tuple[str, str]:
    """Extract refresh_token and client id from an oidc.user key plus its JSON value."""
    raw = value.strip()
    key = ""
    payload = raw
    if raw.startswith("oidc.user:"):
        json_start = raw.find("{")
        if json_start > 0:
            key = raw[:json_start].strip()
            payload = raw[json_start:]
    try:
        document = json.loads(payload)
    except json.JSONDecodeError as error:
        raise ValueError("Clipboard does not contain oidc.user JSON") from error
    if not isinstance(document, Mapping):
        raise ValueError("Clipboard does not contain oidc.user JSON")
    refresh_token = document.get("refresh_token")
    client_id = document.get("client_id") or document.get("clientId")
    if key:
        keyed_client_id = key.rsplit(":", 1)[-1]
        if keyed_client_id:
            client_id = keyed_client_id
    if not isinstance(refresh_token, str) or not refresh_token:
        raise ValueError("oidc.user JSON has no refresh_token")
    if not isinstance(client_id, str) or not client_id:
        client_id = CLIENT_ID
    return refresh_token, client_id


@dataclass(frozen=True)
class AuthSession:
    """Exchanges the stored refresh token for an access token, safely across processes.

    FPL rotates refresh tokens: each one works once and replaying a used one is rejected (and
    may revoke the whole session). So every refresh runs under one cross-process file lock that
    sits next to the token store, re-reads the store inside the lock, and publishes the new
    access token and expiry to a private state file beside the lock, so other processes reuse it
    instead of rotating again.
    """

    store: TokenStore
    authority: str = AUTHORITY
    client_id: str = CLIENT_ID
    http: httpx.Client | None = None
    lock_path: Path | None = None

    def _cache_key(self) -> tuple[str, str, object]:
        return (self.authority, self.client_id, getattr(self.store, "cache_key", id(self.store)))

    def forget(self) -> None:
        """Drop the saved access token after FPL rejects it, so the next read signs in anew."""
        lock_path = self._lock_path()
        state_path = lock_path.with_name(lock_path.name + ".state")
        with _token_mutex, _token_file_lock(lock_path):
            _access_token_cache.pop(self._cache_key(), None)
            entry = _read_token_state(state_path).get(self._state_key(), {})
            kept = {k: v for k, v in entry.items() if k == "pending_refresh_token"}
            _write_token_state(state_path, self._state_key(), kept)

    def access_token(
        self, initial_token: str | None = None, *, require_rotation: bool = False
    ) -> str:
        cache_key = self._cache_key()
        with _token_mutex:
            cached = _access_token_cache.get(cache_key)
            if (
                initial_token is None
                and not require_rotation
                and cached
                and cached[2] > time.time()
            ):
                return cached[1]
            # The process lock is held while checking the cache and refreshing. Other threads
            # wait here and can reuse the cache entry written by the refresh owner.
            return self._refresh_locked(cache_key, initial_token, require_rotation)

    def _lock_path(self) -> Path:
        return Path(self.lock_path or getattr(self.store, "lock_path", None) or TOKEN_LOCK_PATH)

    def _state_key(self) -> str:
        scope = getattr(self.store, "cache_key", "default")
        return hashlib.sha256(repr((self.authority, self.client_id, scope)).encode()).hexdigest()

    def _refresh_locked(
        self, cache_key: tuple[str, str, object], initial_token: str | None, require_rotation: bool
    ) -> str:
        client = self.http or httpx.Client(timeout=20)
        lock_path = self._lock_path()
        state_path = lock_path.with_name(lock_path.name + ".state")
        state_key = self._state_key()
        try:
            with _token_file_lock(lock_path):
                # Another process may have refreshed while this one waited for the lock.
                entry = _read_token_state(state_path).get(state_key, {})
                pending = entry.get("pending_refresh_token")
                if initial_token is None and isinstance(pending, str) and pending:
                    # A rotated token the store could not save earlier; the stored one is spent.
                    if self._save_rotated(pending) is None:
                        entry = {k: v for k, v in entry.items() if k != "pending_refresh_token"}
                        _write_token_state(state_path, state_key, entry)
                        pending = None
                if initial_token is None and not require_rotation:
                    shared = entry.get("access_token")
                    expires_at = entry.get("expires_at")
                    if (
                        isinstance(shared, str)
                        and isinstance(expires_at, (int, float))
                        and expires_at > time.time()
                    ):
                        _access_token_cache[cache_key] = (self.store, shared, float(expires_at))
                        return shared
                if initial_token is not None:
                    refresh_token = initial_token
                elif isinstance(pending, str) and pending:
                    refresh_token = pending
                else:
                    refresh_token = self.store.get()
                try:
                    tokens = self._exchange(client, refresh_token)
                except InvalidGrant:
                    # Something outside this lock (for example `make fpl-login`) may have stored
                    # a newer token after we read it. Retry once with that before giving up.
                    if initial_token is not None or pending:
                        raise
                    latest = self.store.get()
                    if latest == refresh_token:
                        raise
                    tokens = self._exchange(client, latest)
                access_token = tokens.get("access_token")
                rotated = tokens.get("refresh_token")
                if not isinstance(access_token, str) or not access_token:
                    raise ApplyError("FPL sign-in returned no access token")
                if require_rotation and (not isinstance(rotated, str) or not rotated):
                    raise ApplyError("FPL sign-in returned no rotated refresh token")
                new_entry: dict[str, Any] = {}
                expires_in = tokens.get("expires_in")
                if isinstance(expires_in, (int, float)):
                    lifetime = max(0, float(expires_in) - TOKEN_SAFETY_MARGIN)
                    expires_at = time.time() + lifetime
                    new_entry = {"access_token": access_token, "expires_at": expires_at}
                save_error: Exception | None = None
                if isinstance(rotated, str) and rotated:
                    save_error = self._save_rotated(rotated)
                    if save_error is not None:
                        new_entry["pending_refresh_token"] = rotated
                if "access_token" in new_entry and save_error is None:
                    _access_token_cache[cache_key] = (
                        self.store,
                        access_token,
                        float(new_entry["expires_at"]),
                    )
                _write_token_state(state_path, state_key, new_entry)
                if save_error is not None:
                    raise ApplyError(
                        "FPL sign-in could not be saved to the credential file"
                    ) from save_error
                return access_token
        except InvalidGrant:
            raise
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as error:
            raise ApplyError("FPL temporarily unreachable") from error
        finally:
            if self.http is None:
                client.close()

    def _exchange(self, client: httpx.Client, refresh_token: str) -> dict[str, Any]:
        discovery = self._request_with_retry(
            lambda: client.get(f"{self.authority.rstrip('/')}/.well-known/openid-configuration")
        )
        discovery.raise_for_status()
        token_endpoint = discovery.json()["token_endpoint"]
        response = self._request_with_retry(
            lambda: client.post(
                token_endpoint,
                data={
                    "grant_type": "refresh_token",
                    "client_id": self.client_id,
                    "refresh_token": refresh_token,
                },
            ),
            consumes_token=True,
        )
        if response.status_code == 400 and response.json().get("error") == "invalid_grant":
            raise InvalidGrant("FPL sign-in expired; " + LOGIN_HINT)
        response.raise_for_status()
        tokens = response.json()
        if not isinstance(tokens, dict):
            raise ValueError("token response is not an object")
        return tokens

    def _save_rotated(self, rotated: str) -> Exception | None:
        """Persist the new refresh token; the old one is already spent, so never give up early."""
        error: Exception | None = None
        for delay in (*TOKEN_RETRY_DELAYS, None):
            try:
                self.store.set(rotated)
                return None
            except Exception as failure:  # noqa: BLE001 - any store failure leaves the token pending
                error = failure
            if delay is not None:
                time.sleep(delay)
        return error

    @staticmethod
    def _request_with_retry(
        request: Callable[[], httpx.Response], *, consumes_token: bool = False
    ) -> httpx.Response:
        """Retry transient failures. A token exchange may have been processed by the server
        before the failure, so only failures that prove it was not are retried: resending a
        spent refresh token is itself reuse and can revoke the session."""
        for delay in (*TOKEN_RETRY_DELAYS, None):
            try:
                response = request()
            except httpx.HTTPError as error:
                if delay is None or (
                    consumes_token
                    and not isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout))
                ):
                    raise
            else:
                retryable = (
                    response.status_code in (429, 503)
                    if consumes_token
                    else response.status_code >= 500 or response.status_code == 429
                )
                if not retryable or delay is None:
                    return response
            time.sleep(delay)
        raise AssertionError("unreachable")


def _read_token_state(path: Path) -> dict[str, dict[str, Any]]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return document if isinstance(document, dict) else {}


def _write_token_state(path: Path, key: str, entry: dict[str, Any]) -> None:
    """Best effort: a failure here only costs an extra refresh, except for a pending token."""
    state = _read_token_state(path)
    if entry:
        state[key] = entry
    else:
        state.pop(key, None)
    temp_name = ""
    try:
        fd, temp_name = tempfile.mkstemp(dir=path.parent, prefix=".fpl-token-state.")
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(state, file)
            file.flush()
            os.fsync(file.fileno())
        os.chmod(temp_name, 0o600)
        os.replace(temp_name, path)
    except OSError:
        pass
    finally:
        if temp_name:
            Path(temp_name).unlink(missing_ok=True)


@dataclass(frozen=True)
class SignedInTeam:
    entry_id: int
    document: dict[str, Any]

    @property
    def used_chips(self) -> list[dict[str, Any]]:
        """Every chip FPL shows as played, or active for the current Gameweek."""
        return [
            {"name": chip["name"], "event": event}
            for chip in self.document.get("chips", [])
            if chip.get("status_for_entry") in CHIP_USED_STATUSES
            for event in _chip_events(chip)
        ]

    @property
    def active_chips(self) -> list[dict[str, Any]]:
        """Chips played for the current Gameweek; public history lists them after the Deadline."""
        return [
            {"name": chip["name"], "event": event}
            for chip in self.document.get("chips", [])
            if chip.get("status_for_entry") == "active"
            for event in _chip_events(chip)
        ]

    def as_review_team(self) -> tuple[Team, int | None, int | None]:
        picks = self.document["picks"]
        transfers = self.document["transfers"]
        return (
            Team(
                tuple(OwnedPlayer(int(p["element"]), int(p["selling_price"])) for p in picks),
                int(transfers["bank"]),
                int(transfers["limit"]),
                transfers_made=transfers.get("made"),
                hit_points_per_transfer=transfers.get("cost"),
            ),
            next((int(p["element"]) for p in picks if p.get("is_captain")), None),
            next((int(p["element"]) for p in picks if p.get("is_vice_captain")), None),
        )


def _chip_events(chip: Mapping[str, Any]) -> list[Any]:
    events = chip.get("played_by_entry")
    if events is not None:
        if not isinstance(events, list) or not events:
            raise ValueError("played chip is missing played_by_entry Gameweeks")
        return events
    if chip.get("event") is not None:
        return [chip["event"]]
    raise ValueError("played chip is missing its Gameweek")


def _refusal(action: str, response: httpx.Response) -> ApplyError:
    """FPL refused a write: its own reason, trimmed, in the message and the log."""
    try:
        reason = " ".join(_strings(response.json()))
    except ValueError:
        reason = response.text
    reason = " ".join(reason.split())
    if len(reason) > REFUSAL_REASON_LIMIT:
        reason = reason[: REFUSAL_REASON_LIMIT - 1] + "…"
    log.warning("%s refused (HTTP %s): %s", action, response.status_code, reason or "no reason")
    detail = f": {reason}" if reason else ""
    return ApplyError(f"{action} failed (HTTP {response.status_code}){detail}")


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


class FplAccountReader:
    """Reads `/api/me/` and the matching private my-team response with the stored sign-in."""

    def __init__(
        self,
        store: TokenStore,
        *,
        authority: str = AUTHORITY,
        client_id: str = CLIENT_ID,
        base_url: str = FPL_API,
        http: httpx.Client | None = None,
    ) -> None:
        self.store = store
        self.authority = authority
        self.client_id = client_id
        self.base_url = base_url.rstrip("/")
        self.http = http

    def my_team(self, team_id_override: int | None = None) -> SignedInTeam:
        client = self.http or httpx.Client(timeout=20)
        try:
            session = AuthSession(
                self.store,
                authority=self.authority,
                client_id=self.client_id,
                http=client,
            )
            token = session.access_token()
            headers = {
                "X-API-Authorization": f"Bearer {token}",
                "User-Agent": "Mozilla/5.0 (compatible; fpl-agent)",
            }
            me = client.get(f"{self.base_url}/me/", headers=headers)
            me.raise_for_status()
            entry = me.json().get("player", {}).get("entry")
            entry_id = team_id_override if team_id_override is not None else entry
            if isinstance(entry_id, bool) or not isinstance(entry_id, int) or entry_id < 1:
                raise ApplyError("FPL /api/me/ did not include player.entry")
            team = client.get(f"{self.base_url}/my-team/{entry_id}/", headers=headers)
            team.raise_for_status()
            return SignedInTeam(entry_id, team.json())
        except ApplyError:
            raise
        except httpx.HTTPStatusError as error:
            if error.response.status_code in (401, 403):
                session.forget()
                raise InvalidGrant("FPL rejected the sign-in; " + LOGIN_HINT) from error
            raise ApplyError("FPL team read failed (HTTPStatusError)") from error
        except (httpx.HTTPError, ValueError, TypeError, KeyError) as error:
            raise ApplyError(f"FPL team read failed ({type(error).__name__})") from error
        finally:
            if self.http is None:
                client.close()

    def manager_history_chips(self, entry_id: int) -> list[dict[str, Any]]:
        """Read the public manager chip history to cross-check private my-team state."""
        client = self.http or httpx.Client(timeout=20)
        try:
            token = AuthSession(
                self.store,
                authority=self.authority,
                client_id=self.client_id,
                http=client,
            ).access_token()
            response = client.get(
                f"{self.base_url}/entry/{entry_id}/history/",
                headers={
                    "X-API-Authorization": f"Bearer {token}",
                    "User-Agent": "Mozilla/5.0 (compatible; fpl-agent)",
                },
            )
            response.raise_for_status()
            chips = response.json().get("chips")
            if not isinstance(chips, list):
                raise ValueError("manager history has no chips list")
            return [{"name": str(chip["name"]), "event": int(chip["event"])} for chip in chips]
        except (httpx.HTTPError, ValueError, TypeError, KeyError) as error:
            raise ApplyError(f"FPL chip history read failed ({type(error).__name__})") from error
        finally:
            if self.http is None:
                client.close()

    def save_picks(self, team_id: int, payload: dict[str, Any]) -> None:
        client = self.http or httpx.Client(timeout=20)
        try:
            token = AuthSession(
                self.store,
                authority=self.authority,
                client_id=self.client_id,
                http=client,
            ).access_token()
            response = client.post(
                f"{self.base_url}/my-team/{team_id}/",
                json=payload,
                headers={
                    "X-API-Authorization": f"Bearer {token}",
                    "User-Agent": "Mozilla/5.0 (compatible; fpl-agent)",
                },
            )
            if response.status_code not in {200, 202}:
                raise _refusal("FPL picks save", response)
        except ApplyError:
            raise
        except (httpx.HTTPError, ValueError, TypeError) as error:
            raise ApplyError(f"FPL picks save failed ({type(error).__name__})") from error
        finally:
            if self.http is None:
                client.close()


def used_chips_from_my_team(team: SignedInTeam) -> list[Any]:
    """Adapt signed-in chip history to the planner's domain type."""
    from fpl_agent.chips import UsedChip

    return [UsedChip(str(c["name"]), int(c["event"])) for c in team.used_chips]


def cross_check_used_chips(
    team: SignedInTeam, history: list[dict[str, Any]] | None
) -> list[Any] | None:
    """Trust my-team chip instances unless available manager history contradicts them."""
    try:
        from_team = used_chips_from_my_team(team)
        if history is None:
            return from_team
        # Public history lists a chip played for the current Gameweek only after its Deadline.
        active = {(str(chip["name"]), int(chip["event"])) for chip in team.active_chips}
        from_history = [(str(chip["name"]), int(chip["event"])) for chip in history]
        team_records = sorted(
            (c.name, c.event) for c in from_team if (c.name, c.event) not in active
        )
        if team_records != sorted(r for r in from_history if r not in active):
            return None
        return from_team
    except (KeyError, TypeError, ValueError):
        return None


ReadBack = Literal["matched", "mismatch", "unavailable", "none"]


@dataclass(frozen=True)
class ApplyOutcome:
    success: bool
    message: str
    transfer_write_verified: bool = False
    record_event: bool = True
    # Whether any write request was sent to FPL; when False the team is untouched by this call.
    sent: bool = False
    # The read-back after the call: what FPL showed compared with the approved Plan.
    readback: ReadBack = "none"
    differences: tuple[str, ...] = ()


class PlanApplier:
    """Applies the approved Plan through the sole private FPL write boundary.

    It reads the team first and writes only what remains: a team that already matches the Plan
    gets no write, and transfers already made by hand are not repeated. Every write is followed
    by a `my-team` read-back that names any remaining difference.
    """

    def __init__(
        self,
        reader: FplAccountReader,
        *,
        transfers_write_verified: bool = False,
        transfer_writer: TransferWriter | None = None,
        team_id_override: int | None = None,
        dry_run: bool = True,
        tracer: trace.Tracer | None = None,
    ) -> None:
        self.reader = reader
        self.transfers_write_verified = transfers_write_verified
        self.transfer_writer = transfer_writer
        self.team_id_override = team_id_override
        self.dry_run = dry_run
        self.tracer = tracer or trace.get_tracer("fpl_agent.applier")

    def read_team(self) -> SignedInTeam:
        """Read the owner's FPL team; raises ApplyError when it cannot be read."""
        return self.reader.my_team(self.team_id_override)

    def apply(
        self, plan: Any, *, team: Any, chip: str | None = None, before: SignedInTeam | None = None
    ) -> ApplyOutcome:
        with self.tracer.start_as_current_span("apply.step") as span:
            outcome = self._apply(plan, team=team, chip=chip, before=before)
            span.set_attribute("apply.success", outcome.success)
            span.set_attribute("apply.sent", outcome.sent)
            span.set_attribute("apply.readback", outcome.readback)
            if self.dry_run:
                span.set_attribute("apply.dry_run", True)
            return outcome

    def _apply(
        self, plan: Any, *, team: Any, chip: str | None, before: SignedInTeam | None
    ) -> ApplyOutcome:
        if self.dry_run:
            return ApplyOutcome(False, "Dry run: no FPL changes were sent.", record_event=False)
        try:
            before = before if before is not None else self.read_team()
        except ApplyError as error:
            return ApplyOutcome(False, f"{error}. Nothing was sent.", readback="unavailable")
        if not team_differences(plan, before, chip=chip):
            return ApplyOutcome(True, "FPL already matches the approved Plan.", readback="matched")
        remaining = remaining_transfers(plan, team, before)
        if remaining is None:
            return ApplyOutcome(
                False,
                "The FPL squad changed outside the approved Plan. Nothing was sent.",
                readback="mismatch",
                differences=tuple(team_differences(plan, before, chip=chip)),
            )
        # A transfer chip FPL does not show yet: the owner plays it on FPL's transfers page.
        # Transfers are never sent without it, and a lineup that already matches is not re-sent.
        if (
            chip is not None
            and chip in TRANSFER_CHIPS
            and not _chip_played(before, chip, plan.gameweek)
            and (remaining or not _lineup_differences(plan, before, chip))
        ):
            return ApplyOutcome(
                False,
                f"{_play_on_transfers_page(chip)} Nothing was sent.",
                readback="mismatch",
                differences=tuple(team_differences(plan, before, chip=chip)),
            )
        if remaining and not (self.transfers_write_verified and self.transfer_writer):
            return ApplyOutcome(
                False,
                "Make the transfers by hand on FPL first: the transfer request is not verified "
                "yet. Nothing was sent.",
                readback="mismatch",
                differences=tuple(team_differences(plan, before, chip=chip)),
            )
        positions = _positions(before)
        # A team chip is sent with every lineup save, even when active: saving with no chip could
        # cancel it. A transfer chip never is: FPL plays it with transfers, not with the lineup.
        lineup_chip = None if chip in TRANSFER_CHIPS else chip
        try:
            if remaining and self.transfer_writer is not None:
                self.transfer_writer.write(before.entry_id, _with_transfers(plan, remaining), team)
            self.reader.save_picks(
                before.entry_id, picks_payload(plan, chip=lineup_chip, positions=positions)
            )
        except ApplyError as error:
            return self._read_back(plan, before.entry_id, chip, sent_error=str(error))
        return self._read_back(plan, before.entry_id, chip)

    def _read_back(
        self, plan: Any, entry_id: int, chip: str | None, *, sent_error: str | None = None
    ) -> ApplyOutcome:
        prefix = f"{sent_error}. " if sent_error else ""
        try:
            after = self.reader.my_team(entry_id)
        except ApplyError as error:
            return ApplyOutcome(
                False,
                f"{prefix}FPL could not be read back ({error}); the result is unverified.",
                sent=True,
                readback="unavailable",
            )
        differences = team_differences(plan, after, chip=chip)
        if differences:
            suffix = ""
            if chip in TRANSFER_CHIPS and not _chip_played(after, chip, plan.gameweek):
                suffix = f" {_play_on_transfers_page(chip)}"
            return ApplyOutcome(
                False,
                f"{prefix}FPL read-back differs from the approved Plan.{suffix}",
                sent=True,
                readback="mismatch",
                differences=tuple(differences),
            )
        return ApplyOutcome(
            True, "FPL read-back matches the approved Plan.", sent=True, readback="matched"
        )


def picks_payload(
    plan: Any, *, chip: str | None = None, positions: Mapping[int, int] | None = None
) -> dict[str, Any]:
    """The lineup save. With every player's position (FPL `element_type`), the XI is sent
    grouped GK, DEF, MID, FWD as FPL keeps it, in the Plan's order within each group, and the
    bench goalkeeper first. The Plan itself is not reordered."""
    xi, bench = list(plan.starting_xi), list(plan.bench)
    if positions is not None and all(p in positions for p in (*xi, *bench)):
        xi.sort(key=lambda p: positions[p])
        bench.sort(key=lambda p: positions[p] != GOALKEEPER)
    picks = [
        {
            "element": player_id,
            "position": position,
            "is_captain": player_id == plan.captain,
            "is_vice_captain": player_id == plan.vice_captain,
        }
        for position, player_id in enumerate((*xi, *bench), start=1)
    ]
    return {"chip": chip, "picks": picks}


GOALKEEPER = 1


def _positions(current: SignedInTeam) -> dict[int, int] | None:
    """Each player's position (`element_type`) from the my-team read. A player still to be
    bought is not in it, so the save then keeps the Plan's order."""
    try:
        return {
            int(p["element"]): int(p["element_type"]) for p in current.document.get("picks", [])
        }
    except (KeyError, TypeError, ValueError):
        return None


def _lineup_differences(plan: Any, current: SignedInTeam, chip: str | None) -> list[str]:
    return team_differences(plan, current, chip=None if chip in TRANSFER_CHIPS else chip)


def _play_on_transfers_page(chip: str) -> str:
    return f"The app cannot play the {label(chip)}: play it on FPL's transfers page."


def remaining_transfers(plan: Any, team: Any, current: SignedInTeam) -> tuple[Any, ...] | None:
    """The Plan's transfers FPL does not show yet, or None when the squad left the Plan's path.

    The squad may be the approved starting squad with any subset of the Plan's transfers made.
    """
    start = {p.player_id for p in team.players}
    now = {int(p["element"]) for p in current.document.get("picks", [])}
    done = [t for t in plan.transfers if t.out_id not in now and t.in_id in now]
    left = [t for t in plan.transfers if t.out_id in now and t.in_id not in now]
    if len(done) + len(left) != len(plan.transfers):
        return None
    expected = (start - {t.out_id for t in done}) | {t.in_id for t in done}
    return tuple(left) if now == expected else None


def team_differences(plan: Any, current: SignedInTeam, *, chip: str | None) -> list[str]:
    """Everything FPL still shows differently from the approved Plan, in checklist order."""
    names: dict[int, str] = dict(plan.names)
    for t in plan.transfers:
        names.setdefault(t.out_id, t.out_name)
        names.setdefault(t.in_id, t.in_name)

    def name(player_id: int) -> str:
        return names.get(player_id, f"player {player_id}")

    picks = current.document.get("picks", [])
    try:
        order = [int(p["element"]) for p in sorted(picks, key=lambda p: int(p["position"]))]
        captain = next((int(p["element"]) for p in picks if p.get("is_captain")), None)
        vice = next((int(p["element"]) for p in picks if p.get("is_vice_captain")), None)
    except (KeyError, TypeError, ValueError):
        return ["FPL returned a team the app cannot read."]
    squad = set(order)
    expected_squad = {*plan.starting_xi, *plan.bench}
    differences: list[str] = []
    planned = {t.in_id for t in plan.transfers}
    for t in plan.transfers:
        if t.in_id not in squad:
            differences.append(f"Transfer out {name(t.out_id)} and in {name(t.in_id)}.")
    for player_id in sorted(expected_squad - squad - planned):
        differences.append(f"{name(player_id)} should be in the squad.")
    for player_id in sorted(squad - expected_squad - {t.out_id for t in plan.transfers}):
        differences.append(f"{name(player_id)} is not in the approved Plan.")
    if squad == expected_squad:
        size = len(plan.starting_xi)
        starting = set(order[:size])
        for player_id in plan.starting_xi:
            if player_id not in starting:
                differences.append(f"Start {name(player_id)}.")
        if list(plan.bench) != order[size:] and set(plan.bench) == set(order[size:]):
            bench = ", ".join(name(p) for p in plan.bench)
            differences.append(f"Set the bench order to {bench}.")
        bank = current.document.get("transfers", {}).get("bank")
        if bank is not None and int(bank) != plan.bank_after:
            differences.append(
                f"Bank should be {plan.bank_after / 10:.1f}m (FPL has {int(bank) / 10:.1f}m)."
            )
    if captain != plan.captain:
        held = f" (FPL has {name(captain)})" if captain is not None else ""
        differences.append(f"Captain should be {name(plan.captain)}{held}.")
    if vice != plan.vice_captain:
        held = f" (FPL has {name(vice)})" if vice is not None else ""
        differences.append(f"Vice-captain should be {name(plan.vice_captain)}{held}.")
    if chip is not None and not _chip_played(current, chip, plan.gameweek):
        where = " on FPL's transfers page" if chip in TRANSFER_CHIPS else ""
        differences.append(f"Play {label(chip)}{where}.")
    return differences


def _chip_played(current: SignedInTeam, chip: str, gameweek: int) -> bool:
    """FPL shows the chip active or played for this Gameweek; an earlier use does not count."""
    for item in current.document.get("chips", []):
        if item.get("name") != chip or item.get("status_for_entry") not in CHIP_USED_STATUSES:
            continue
        events = item.get("played_by_entry") or [item.get("event")]
        if gameweek in events:
            return True
    return False


def _with_transfers(plan: Any, transfers: tuple[Any, ...]) -> Any:
    from dataclasses import replace

    return replace(plan, transfers=transfers)


class TransferWriter(Protocol):
    def write(self, entry_id: int, plan: Any, team: Any) -> None: ...


class CommunityTransferWriter:
    """Unverified community-documented payload; never enabled by default."""

    def __init__(self, reader: FplAccountReader) -> None:
        self.reader = reader

    def write(self, entry_id: int, plan: Any, team: Any) -> None:
        client = self.reader.http or httpx.Client(timeout=20)
        try:
            token = AuthSession(
                self.reader.store,
                authority=self.reader.authority,
                client_id=self.reader.client_id,
                http=client,
            ).access_token()
            response = client.post(
                f"{self.reader.base_url}/transfers/",
                json=transfer_payload(entry_id, plan, team),
                headers={
                    "X-API-Authorization": f"Bearer {token}",
                    "User-Agent": "Mozilla/5.0 (compatible; fpl-agent)",
                },
            )
            if response.status_code not in {200, 202}:
                raise _refusal("FPL transfer save", response)
        except ApplyError:
            raise
        except (httpx.HTTPError, ValueError, TypeError) as error:
            raise ApplyError(f"FPL transfer save failed ({type(error).__name__})") from error
        finally:
            if self.reader.http is None:
                client.close()


def transfer_payload(entry_id: int, plan: Any, team: Any) -> dict[str, Any]:
    owned_prices = {player.player_id: player.selling_price for player in team.players}
    return {
        "chip": None,
        "entry": entry_id,
        "event": plan.gameweek,
        "transfers": [
            {
                "element_in": transfer.in_id,
                "element_out": transfer.out_id,
                "purchase_price": transfer.buy_price,
                "selling_price": owned_prices[transfer.out_id],
            }
            for transfer in plan.transfers
        ],
    }


def import_clipboard_token(
    *,
    clipboard: Callable[[], str],
    store: TokenStore,
    authority: str = AUTHORITY,
    http: httpx.Client | None = None,
) -> None:
    """Verify one clipboard refresh token, then persist only the rotated token."""
    refresh_token, client_id = oidc_credentials_from_clipboard(clipboard())
    AuthSession(store, authority=authority, client_id=client_id, http=http).access_token(
        initial_token=refresh_token, require_rotation=True
    )


def _clipboard_value(value: str) -> Callable[[], str]:
    return lambda: value


def run_fpl_login(
    *,
    clipboard: Callable[[], str] | None = None,
    read_input: Callable[[str], str] | None = None,
    store: TokenStore | None = None,
    http: httpx.Client | None = None,
) -> int:
    """Interactive clipboard bootstrap; only the rotated refresh token is stored, in the file."""
    import sys

    print(
        "Run in fantasy.premierleague.com DevTools Console: "
        "copy(localStorage.getItem(Object.keys(localStorage).find(k=>k.startsWith("
        "'oidc.user:'))))"
    )
    clipboard_reader = clipboard or (
        lambda: subprocess.run(["pbpaste"], check=True, capture_output=True, text=True).stdout
    )
    prompt = read_input or input
    try:
        token_store = store or login_token_store()
    except ApplyError as error:
        print(f"FPL login failed at credential file: {error}", file=sys.stderr)
        return 1
    for attempt in range(3):
        prompt("Copy the value in DevTools, then press Enter here: ")
        try:
            value = clipboard_reader()
        except (OSError, subprocess.CalledProcessError):
            value = ""
        try:
            oidc_credentials_from_clipboard(value)
        except ValueError:
            print(
                "Clipboard doesn't contain the oidc.user value. Run the DevTools line, "
                "then press Enter",
                file=sys.stderr,
            )
            if attempt < 2:
                continue
            return 1
        try:
            import_clipboard_token(clipboard=_clipboard_value(value), store=token_store, http=http)
        except ValueError as error:
            print(f"FPL login failed at parse: {error}", file=sys.stderr)
            return 1
        except ApplyError as error:
            print(f"FPL login failed at token exchange: {error}", file=sys.stderr)
            return 1
        except (OSError, subprocess.CalledProcessError, EOFError) as error:
            print(f"FPL login failed at token save: {error}", file=sys.stderr)
            return 1
        break
    else:
        return 1
    print("FPL login succeeded")
    if store is None and remove_legacy_keychain_item():
        print("Removed the old Keychain copy of the FPL sign-in; the credential file is now used.")
    return 0


def login_main() -> None:
    raise SystemExit(run_fpl_login())
