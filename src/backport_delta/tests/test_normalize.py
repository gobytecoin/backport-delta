import unittest

from backport_delta.normalize import Normalizer, collapse_ws_outside_strings


class TestCollapse(unittest.TestCase):
    def test_collapses_outside_strings(self):
        self.assertEqual(
            collapse_ws_outside_strings("int   x   =  1;"), "int x = 1;"
        )

    def test_preserves_spaces_inside_strings(self):
        self.assertEqual(
            collapse_ws_outside_strings('LogPrintf("a    b   c");'),
            'LogPrintf("a    b   c");',
        )

    def test_mixed_string_and_code(self):
        self.assertEqual(
            collapse_ws_outside_strings('if (x)   f("hi   there")  ;'),
            'if (x) f("hi   there") ;',
        )


class TestNormalizer(unittest.TestCase):
    TOKEN_MAP = [
        {"from": "bitcoind", "to": "dashd"},
        {"from": "CChainState", "to": "Chainstate", "applies_from_group": "g2"},
    ]

    def test_token_map_upstream_only(self):
        n = Normalizer(self.TOKEN_MAP, "g1", ["g1", "g2"])
        line = 'Please restart bitcoind.'
        self.assertEqual(n.norm_line(line, "U"), "Please restart dashd.")
        # dash side never gets the token map applied
        self.assertEqual(n.norm_line(line, "D"), "Please restart bitcoind.")

    def test_trailing_ws_stripped(self):
        n = Normalizer([], "g1", ["g1"])
        self.assertEqual(n.norm_line("foo();   \t", "U"), "foo();")

    def test_applies_from_group_gate_inactive_before(self):
        n = Normalizer(self.TOKEN_MAP, "g1", ["g1", "g2"])
        self.assertEqual(n.norm_line("CChainState x", "U"), "CChainState x")

    def test_applies_from_group_gate_active_at_or_after(self):
        n = Normalizer(self.TOKEN_MAP, "g2", ["g1", "g2"])
        self.assertEqual(n.norm_line("CChainState x", "U"), "Chainstate x")

    def test_guard_group_absent_is_inactive(self):
        n = Normalizer(self.TOKEN_MAP, "g1", ["g1"])  # g2 not present
        self.assertEqual(n.norm_line("CChainState x", "U"), "CChainState x")


if __name__ == "__main__":
    unittest.main()
