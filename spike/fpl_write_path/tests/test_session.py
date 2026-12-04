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

