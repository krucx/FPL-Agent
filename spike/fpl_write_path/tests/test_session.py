import json
import unittest

from spike.fpl_write_path.session import Session, redact


class FakeStore:
    def __init__(self, token):
        self.token = token
        self.writes = []

    def get(self):
        return self.token

    def set(self, value):
        self.writes.append(value)
        self.token = value


class SessionTest(unittest.TestCase):
    def test_rotated_refresh_token_is_stored_before_access_token_is_returned(self):
        store = FakeStore("old-refresh")
        calls = []

        def post(url, form):
            calls.append(form)
            return {"access_token": "acc", "refresh_token": "new-refresh"}

        access = Session(store, post).access_token()
        self.assertEqual(access, "acc")
        self.assertEqual(store.token, "new-refresh")
        self.assertEqual(calls[0]["grant_type"], "refresh_token")
        self.assertEqual(calls[0]["refresh_token"], "old-refresh")

    def test_failed_exchange_leaves_store_untouched(self):
        store = FakeStore("old-refresh")

        def post(url, form):
            raise RuntimeError("HTTP 400")

        with self.assertRaises(RuntimeError):
            Session(store, post).access_token()
        self.assertEqual(store.writes, [])

    def test_redact_hides_secrets(self):
        out = redact(json.dumps({"access_token": "abc", "x": 1, "refresh_token": "def"}))
        self.assertNotIn("abc", out)
        self.assertNotIn("def", out)


if __name__ == "__main__":
    unittest.main()


class DotenvFallbackTest(unittest.TestCase):
    def test_env_token_used_cleaned_then_moved_to_keychain(self):
        import os
        import tempfile

        from spike.fpl_write_path.session import DotenvFallbackStore

        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, ".env")
            with open(path, "w") as f:
                f.write('FPL_TEAM_ID=1\nFPL_OIDC_REFRESH_TOKEN=" tok.en \'\n')
            keychain = FakeStore("old")
            store = DotenvFallbackStore(keychain, path)
            self.assertEqual(store.get(), "tok.en")
            store.set("rotated")
            self.assertEqual(keychain.token, "rotated")
            self.assertEqual(open(path).read(), "FPL_TEAM_ID=1\n")
            self.assertEqual(store.get(), "rotated")
