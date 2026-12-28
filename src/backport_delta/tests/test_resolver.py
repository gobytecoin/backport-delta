import unittest

from backport_delta.model import Commit
from backport_delta.resolver import resolve_groups, resolve_upstream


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

    def test_dash_backport_inside_target_merge_and_supplement(self):
        commits = [
            C("333333333333", "Merge #202: backport: Dash #7352 (difficulty)"),
            C("444444444444", "backport: partial Dash #7352 (follow-up)"),
        ]
        groups = resolve_groups(commits, "dashpay/dash", "develop")
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0].key, "dash#7352")
        self.assertEqual(groups[0].roles, ["primary", "supplement"])
        self.assertIn("Merge dashpay/dash#7352", groups[0].resolution_command)
        self.assertTrue(groups[0].resolution_command.endswith(" develop"))

    def test_dash_fully_qualified_reference(self):
        groups = resolve_groups(
            [C("555555555555", "Merge dashpay/dash#8617: translations")],
            "dashpay/dash", "develop",
        )
        self.assertEqual(groups[0].key, "dash#8617")
        self.assertEqual(groups[0].state, "ok")

    def test_multiple_dash_pr_references_are_not_guessed(self):
        groups = resolve_groups(
            [C("666666666666", "Merge #202: backport: Dash #7352, #8587")],
            "dashpay/dash", "develop",
        )
        self.assertEqual(groups[0].state, "unmapped")

    def test_dash_upstream_resolution_uses_dash_repo(self):
        group = resolve_groups(
            [C("777777777777", "backport: Dash #8617")],
            "dashpay/dash", "develop",
        )[0]

        class Upstream:
            def find_merge_commits(self, pr, branch, upstream_repo):
                self.lookup = (pr, branch, upstream_repo)
                return ["a" * 40]

            def parent(self, sha, n):
                return "b" * 40

            def commit_subject(self, sha):
                return "Merge dashpay/dash#8617: translations"

        repo = Upstream()
        resolve_upstream(group, repo, "develop")
        self.assertEqual(repo.lookup, (8617, "develop", "dashpay/dash"))
        self.assertEqual(group.upstream_title, "translations")
        self.assertTrue(group.upstream_verified)

    def test_dash_upstream_resolution_strips_squash_pr_suffix(self):
        group = resolve_groups(
            [C("777777777777", "backport: Dash #4463")],
            "dashpay/dash", "develop",
        )[0]

        class Upstream:
            def find_merge_commits(self, pr, branch, upstream_repo):
                return ["a" * 40]

            def parent(self, sha, n):
                return "b" * 40

            def commit_subject(self, sha):
                return "Coinjoin cs adjustments (#4463)"

        resolve_upstream(group, Upstream(), "develop")
        self.assertEqual(group.upstream_title, "Coinjoin cs adjustments")

    def test_dash_sha_trailer_is_supported(self):
        sha = "a" * 40
        group = resolve_groups(
            [C("888888888888", "backport: import commit",
               f"backport: import commit\n\nBackport-Of: {sha}\n")],
            "dashpay/dash", "develop",
        )[0]
        self.assertEqual(group.upstream_sha, sha)
        self.assertEqual(group.resolution_method, "trailer-sha")

    def test_dash_pr_and_sha_body_references_are_ambiguous(self):
        group = resolve_groups(
            [C("999999999999", "backport: import",
               "backport: import\n\nDash #7352 plus Dash deadbee\n")],
            "dashpay/dash", "develop",
        )[0]
        self.assertEqual(group.state, "unmapped")


if __name__ == "__main__":
    unittest.main()
