"""FPL sign-in via the PingOne OIDC refresh-token grant (spike).

The refresh token is the only credential. It rotates on every exchange, so the new
one is written to the Keychain before the access token is used.
"""
import json
import re
import subprocess
import urllib.parse
import urllib.request

import os

# Public OIDC client of the FPL web app (from the localStorage key oidc.user:<authority>:<client_id>).
AUTHORITY = os.environ.get("FPL_OIDC_AUTHORITY", "https://account.premierleague.com/as")
CLIENT_ID = os.environ.get("FPL_OIDC_CLIENT_ID", "bfcbaf69-aade-4c1b-8f00-c1cb8a193030")
KEYCHAIN_SERVICE = "fpl-agent"
KEYCHAIN_ACCOUNT = "fpl-oidc-refresh-token"


class KeychainStore:
    """macOS Keychain via the `security` CLI."""

    def __init__(self, service=KEYCHAIN_SERVICE, account=KEYCHAIN_ACCOUNT):
        self.service, self.account = service, account

    def get(self):
        r = subprocess.run(
            ["security", "find-generic-password", "-s", self.service, "-a", self.account, "-w"],
            capture_output=True, text=True,
        )
        if r.returncode != 0:
            raise LookupError(f"Keychain item {self.service}/{self.account} not found")
        return r.stdout.strip()

    def set(self, value):
        # -U updates in place. The value is briefly visible in argv; acceptable for a local spike.
        subprocess.run(
            ["security", "add-generic-password", "-U", "-s", self.service, "-a", self.account, "-w", value],
            check=True, capture_output=True,
        )


def http_post_form(url, form):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(form).encode(), method="POST")
    req.add_header("Content-Type", "application/x-www-form-urlencoded")
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def discover_token_endpoint(authority=AUTHORITY):
    with urllib.request.urlopen(f"{authority}/.well-known/openid-configuration", timeout=20) as r:
        return json.loads(r.read())["token_endpoint"]


class Session:
    def __init__(self, store, post=http_post_form, token_url=None):
        self.store, self.post, self.token_url = store, post, token_url

    def access_token(self):
        url = self.token_url or discover_token_endpoint()
        tok = self.post(url, {
            "grant_type": "refresh_token",
            "client_id": CLIENT_ID,
            "refresh_token": self.store.get(),
        })
        if tok.get("refresh_token"):
            self.store.set(tok["refresh_token"])
        return tok["access_token"]


def redact(text):
    return re.sub(r'("(?:access_token|refresh_token|id_token)"\s*:\s*")[^"]*', r'\1<redacted>', text)


class DotenvFallbackStore:
    """One-time bootstrap: use FPL_OIDC_REFRESH_TOKEN from a .env file if present.

    After a successful exchange the rotated token goes to the primary store (Keychain)
    and the line is removed from the file. The value is never printed.
    """

    KEY = "FPL_OIDC_REFRESH_TOKEN"

    def __init__(self, primary, path=".env"):
        self.primary, self.path = primary, path

    def _lines(self):
        try:
            with open(self.path) as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []

    def get(self):
        for line in self._lines():
            k, _, v = line.partition("=")
            if k.strip() == self.KEY and v.strip():
                return v.strip().strip("\"'").strip()
        return self.primary.get()

    def set(self, value):
        self.primary.set(value)
        kept = [l for l in self._lines() if l.partition("=")[0].strip() != self.KEY]
        with open(self.path, "w") as f:
            f.write("".join(l + "\n" for l in kept))
