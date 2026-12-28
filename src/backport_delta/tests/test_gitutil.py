import os
import subprocess
import tempfile
import unittest

from backport_delta.gitutil import GitRepo
from backport_delta.tests.gitfixture import RepoBuilder


class TestDashUpstreamResolution(unittest.TestCase):
    def test_find_merge_commits_finds_squash_commit(self):
        with tempfile.TemporaryDirectory() as root:
            working = os.path.join(root, "working")
            mirror = os.path.join(root, "dash.git")
            builder = RepoBuilder(working, branch="develop")
            builder.commit("initial", {"file.txt": "base\n"})
            squash = builder.commit(
                "Coinjoin cs adjustments (#4463)",
                {"file.txt": "backported\n"},
            )
            subprocess.run(
                ["git", "clone", "--bare", working, mirror],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )

            matches = GitRepo(mirror).find_merge_commits(
                4463, "develop", "dashpay/dash"
            )

        self.assertEqual(matches, [squash])


if __name__ == "__main__":
    unittest.main()
