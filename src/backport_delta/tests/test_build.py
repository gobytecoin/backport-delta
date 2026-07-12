import unittest

from backport_delta.build import build_manifest
from backport_delta.model import ChangeBlock, Commit, FilePatch, Group
from backport_delta.validator import validate_manifest


def blk(removed=None, added=None, header="@@ -1,1 +1,1 @@", cb=None, ca=None):
    return ChangeBlock(header, removed or [], added or [], cb or [], ca or [])


def make_manifest():
    group = Group(
        key="bitcoin#100",
        state="ok",
        commits=[Commit("aaaaaaaaaaaa", "Merge bitcoin/bitcoin#100: demo")],
        roles=["primary"],
        upstream_pr=100,
        resolution_method="merge-log-grep",
        resolution_command="git log ... 100 ... master",
        upstream_verified=False,
    )
    supplement = Commit("cccccccccccc", "backport: adapt for bitcoin#100")
    group.commits.append(supplement)
    group.roles.append("supplement")

    # a.cpp: identical-via-token-map + different + upstream-only + dash-only
    u_a = FilePatch("a.cpp", "a.cpp", blocks=[
        blk(removed=["msg bitcoind here"], added=["stable_line"]),      # -> identical(norm)
        blk(removed=["callOld()"], added=["callNew(1)"]),               # -> different
        blk(added=["only_upstream_added"]),                            # -> upstream-only
    ])
    d_a = FilePatch("a.cpp", "a.cpp", blocks=[
        blk(removed=["msg dashd here"], added=["stable_line"]),
        blk(removed=["callOld()"], added=["callNew(2)"]),
        blk(added=["only_dash_added"]),                               # -> dash-only
    ])
    # e.cpp: upstream-only file (no dash counterpart) -> unpaired upstream-only
    u_e = FilePatch("src/only_up.cpp", "src/only_up.cpp", blocks=[
        blk(added=["brand_new_upstream()"]),
    ])
    # b.cpp: dash-only file (no upstream counterpart)
    d_b = FilePatch(None, "src/evo/b.cpp", blocks=[
        blk(added=["dash_specific()"]),
    ])
    # supplement file
    s_c = FilePatch(None, "src/test/c.cpp", blocks=[
        blk(added=["SetupDashTestContext();"]),
    ])

    extraction = (group, [u_a, u_e], [d_a, d_b], [("cccccccccccc", [s_c])])

    source = {
        "repo": "PastaPastaPasta/dash", "pr": 50,
        "head_sha": "a" * 40, "base_branch": "develop",
        "base_sha": "b" * 40,
    }
    generator = {"version": "test/0"}
    matcher = {
        "params_version": "test-1", "score_threshold": "3/10",
        "token_map_version": "test-1",
        "token_map": [{"from": "bitcoind", "to": "dashd"}],
        "path_map_version": "test-1", "path_map": [],
    }
    return build_manifest(source, generator, matcher, [extraction],
                          "2026-07-12T00:00:00Z")


class TestBuild(unittest.TestCase):
    def setUp(self):
        self.m = make_manifest()

    def test_manifest_valid(self):
        ok, errs = validate_manifest(self.m)
        self.assertTrue(ok, f"invalid: {errs}")

    def test_token_map_identical_raw_not_equal(self):
        diffs = self.m["groups"][0]["differences"]
        ident = [d for d in diffs if d["class"] == "identical"]
        self.assertEqual(len(ident), 1)
        self.assertFalse(ident[0]["raw_equal"])
        # upstream removed_norm applied token map; dash side unchanged
        self.assertEqual(ident[0]["upstream_hunk"]["removed_norm"],
                         ["msg dashd here"])

    def test_classes_present(self):
        diffs = self.m["groups"][0]["differences"]
        classes = sorted({d["class"] for d in diffs})
        self.assertEqual(classes,
                         ["dash-only", "different", "identical", "upstream-only"])

    def test_supplement_is_dash_only(self):
        diffs = self.m["groups"][0]["differences"]
        supp = [d for d in diffs if d["role"] == "supplement"]
        self.assertTrue(supp)
        self.assertTrue(all(d["class"] == "dash-only" for d in supp))

    def test_different_has_intraline(self):
        diffs = self.m["groups"][0]["differences"]
        diff = [d for d in diffs if d["class"] == "different"][0]
        self.assertIn("intraline", diff)
        self.assertTrue(diff["intraline"])

    def test_counts_match(self):
        g = self.m["groups"][0]
        c = g["counts"]
        self.assertEqual(c["identical"], 1)
        self.assertEqual(c["different"], 1)
        # upstream-only: a.cpp lone add (paired) + only_up.cpp (unpaired) = 2
        self.assertEqual(c["upstream_only"], 2)
        # dash-only: a.cpp lone add + b.cpp + supplement c.cpp = 3
        self.assertEqual(c["dash_only"], 3)

    def test_unpaired_upstream_only_dash_command_names_dash_sha(self):
        diffs = self.m["groups"][0]["differences"]
        # The unpaired upstream-only file has no dash_path.
        unpaired = [d for d in diffs
                    if d["class"] == "upstream-only" and d["dash_path"] is None]
        self.assertEqual(len(unpaired), 1)
        prov = unpaired[0]["provenance"]
        uc, dc = prov["upstream_command"], prov["dash_command"]
        # Upstream and Dash commands must be genuinely distinct evidence.
        self.assertNotEqual(uc, dc)
        # The Dash command names the primary Dash SHA and the upstream path
        # (used as the best available inspection path).
        primary_sha = self.m["groups"][0]["commits"][0]["sha"]
        self.assertIn(primary_sha, dc)
        self.assertNotIn(primary_sha, uc)
        self.assertIn("src/only_up.cpp", dc)


if __name__ == "__main__":
    unittest.main()
