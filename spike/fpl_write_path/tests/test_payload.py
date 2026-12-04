import unittest

from spike.fpl_write_path.picks import picks_payload

TEAM = {"picks": [
    {"element": 10, "position": 1, "is_captain": False, "is_vice_captain": False, "selling_price": 50, "multiplier": 1},
    {"element": 11, "position": 2, "is_captain": True, "is_vice_captain": False, "selling_price": 99, "multiplier": 2},
]}


class PayloadTest(unittest.TestCase):
    def test_unchanged_picks_payload_has_only_the_fields_fpl_expects(self):
        self.assertEqual(picks_payload(TEAM), {"chip": None, "picks": [
            {"element": 10, "position": 1, "is_captain": False, "is_vice_captain": False},
            {"element": 11, "position": 2, "is_captain": True, "is_vice_captain": False},
        ]})


if __name__ == "__main__":
    unittest.main()
