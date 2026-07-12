import unittest

from backport_delta.model import Commit
from backport_delta.resolver import resolve_groups


def C(sha, subject, message=None):
    return Commit(sha=sha, subject=subject, message=message or subject)


class TestResolver(unittest.TestCase):
    def test_merge_primary(self):
        g = resolve_groups([C("aaaaaaaaaaaa", "Merge bitcoin/bitcoin#25308: refactor foo")])
        self.assertEqual(len(g), 1)
        self.assertEqual(g[0].key, "bitcoin#25308")
        self.assertEqual(g[0].state, "ok")
        self.assertEqual(g[0].roles, ["primary"])
        self.assertIn("25308", g[0].resolution_command)

    def test_bitcoin_era_merge(self):
        g = resolve_groups([C("bbbbbbbbbbbb", "Merge #12345: some old backport")])
        self.assertEqual(g[0].key, "bitcoin#12345")

    def test_supplement_attaches_to_primary(self):
        commits = [
            C("aaaaaaaaaaaa", "Merge bitcoin/bitcoin#25667: assumeutxo"),
            C("bbbbbbbbbbbb", "backport: adapt Dash chainstate init for bitcoin#25667"),
        ]
        g = resolve_groups(commits)
        self.assertEqual(len(g), 1)
        self.assertEqual(g[0].roles, ["primary", "supplement"])
        self.assertEqual(len(g[0].commits), 2)

    def test_backport_merge_is_primary_not_supplement(self):
        g = resolve_groups([C("cccccccccccc", "backport: Merge bitcoin/bitcoin#27626: parallel")])
        self.assertEqual(g[0].roles, ["primary"])
        self.assertEqual(g[0].key, "bitcoin#27626")

    def test_trailer_preferred(self):
        msg = "some subject line\n\nBody text.\n\nBackport-Of: bitcoin/bitcoin#25667\n"
        g = resolve_groups([C("dddddddddddd", "some subject line", msg)])
        self.assertEqual(g[0].key, "bitcoin#25667")

    def test_multiple_trailers_unmapped(self):
        msg = ("subj\n\nBackport-Of: bitcoin/bitcoin#100\n"
               "Backport-Of: bitcoin/bitcoin#200\n")
        g = resolve_groups([C("eeeeeeeeeeee", "subj", msg)])
        self.assertEqual(g[0].state, "unmapped")
        self.assertTrue(g[0].mapping_evidence)

    def test_multi_pr_subject_unmapped(self):
        g = resolve_groups([C("ffffffffffff",
                              "Merge #7431: backport: Merge bitcoin#25077, 26533")])
        self.assertEqual(g[0].state, "unmapped")
        self.assertTrue(g[0].key.startswith("unmapped:"))

    def test_unmapped_plain_commit(self):
        g = resolve_groups([C("111111111111", "fix: unrelated local change")])
        self.assertEqual(g[0].state, "unmapped")

    def test_duplicate_primary_unmapped(self):
        commits = [
            C("aaaaaaaaaaaa", "Merge bitcoin/bitcoin#25308: first"),
            C("bbbbbbbbbbbb", "Merge bitcoin/bitcoin#25308: second"),
        ]
        g = resolve_groups(commits)
        self.assertEqual(len(g), 2)
        self.assertEqual(g[0].state, "ok")
        self.assertEqual(g[1].state, "unmapped")

    def test_supplement_without_primary_unmapped(self):
        g = resolve_groups([C("bbbbbbbbbbbb",
                              "backport: adapt something for bitcoin#99999")])
        self.assertEqual(g[0].state, "unmapped")
        self.assertIn("no preceding primary", g[0].mapping_evidence[-1].outcome)

    def test_body_fallback(self):
        msg = "backport: adapt tests\n\nThis mirrors bitcoin/bitcoin#40404 exactly.\n"
        # subject has no bitcoin# ref, so falls to body parse
        g = resolve_groups([C("222222222222", "backport: adapt tests", msg)])
        self.assertEqual(g[0].key, "bitcoin#40404")


if __name__ == "__main__":
    unittest.main()
