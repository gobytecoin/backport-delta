import os
import subprocess
import tempfile
import unittest

from backport_delta.config import default_matcher
from backport_delta.generate import generate
from backport_delta.gitutil import GitRepo
from backport_delta.tests.gitfixture import RepoBuilder


class TestGenerate(unittest.TestCase):
    def test_base_sync_merge_is_not_reported_as_a_pr_commit(self):
        with tempfile.TemporaryDirectory() as root:
            working = os.path.join(root, "working")
            mirror = os.path.join(root, "target.git")
            builder = RepoBuilder(working, branch="develop")
            builder.commit("initial", {"src/file.cpp": "base\n"})
            old_base = builder.head()

            builder.checkout_new("backports", old_base)
            target_commit = builder.commit(
                "backport: Dash #7352",
                {"src/file.cpp": "GoByte backport\n"},
            )

            builder.checkout("develop")
            base = builder.commit("advance target base", {"base.txt": "base\n"})
            builder.checkout("backports")
            head = builder.merge_no_ff(
                "Merge branch 'develop' into backports", "develop"
            )
            subprocess.run(
                ["git", "clone", "--bare", working, mirror],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )

            manifest = generate(
                GitRepo(mirror), None, "gobytecoin/gobyte", 7352,
                head, "develop", base, "2026-12-28T00:00:00Z",
                "fixture/test", default_matcher(
                    "dashpay/dash", "gobytecoin/gobyte"
                ),
                upstream_branch="develop", upstream_repo="dashpay/dash",
            )

        self.assertEqual(manifest["run"]["state"], "ok")
        self.assertEqual(manifest["summary"]["groups_total"], 1)
        self.assertEqual(
            manifest["groups"][0]["commits"][0]["sha"], target_commit
        )
        self.assertNotIn(
            head, [c["sha"] for g in manifest["groups"]
                   for c in g["commits"]]
        )

    def test_internal_merge_still_returns_e3(self):
        with tempfile.TemporaryDirectory() as root:
            working = os.path.join(root, "working")
            mirror = os.path.join(root, "target.git")
            builder = RepoBuilder(working, branch="develop")
            base = builder.commit("initial", {"src/file.cpp": "base\n"})

            builder.checkout_new("backports", base)
            builder.commit(
                "backport: Dash #7352",
                {"src/file.cpp": "GoByte backport\n"},
            )
            builder.checkout_new("other", base)
            builder.commit("unrelated change", {"other.txt": "other\n"})
            builder.checkout("backports")
            head = builder.merge_no_ff("Merge unrelated branch", "other")
            subprocess.run(
                ["git", "clone", "--bare", working, mirror],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )

            manifest = generate(
                GitRepo(mirror), None, "gobytecoin/gobyte", 7352,
                head, "develop", base, "2026-12-28T00:00:00Z",
                "fixture/test", default_matcher(
                    "dashpay/dash", "gobytecoin/gobyte"
                ),
                upstream_branch="develop", upstream_repo="dashpay/dash",
            )

        self.assertEqual(manifest["run"]["state"], "error")
        self.assertEqual(manifest["run"]["error_code"], "E3")


if __name__ == "__main__":
    unittest.main()
