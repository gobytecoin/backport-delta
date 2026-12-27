"""End-to-end tests over real (deterministic) synthetic git repos.

Covers the full pipeline (plumbing -> resolve -> extract -> match -> manifest)
including a byte-identical golden manifest, determinism, and the E-states
(unmapped, upstream-unresolved, binary skip).
"""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from backport_delta.config import default_matcher
from backport_delta.generate import generate
from backport_delta.gitutil import GitRepo
from backport_delta.manifest import canonical_json
from backport_delta.validator import validate_manifest
from backport_delta.tests.gitfixture import RepoBuilder

_GOLDEN = Path(__file__).resolve().parent / "goldens" / "e2e_manifest.json"

FOO_BASE = "int foo() {\n    return 1;\n}\n"
FOO_NEW = "int foo() {\n    return 2;\n}\n"
BAR_BASE = "void bar() {\n    setup();\n}\n"
BAR_NEW = 'void bar() {\n    setup();\n    LogPrintf("bar in bitcoind\\n");\n}\n'
BAR_NEW_DASH = 'void bar() {\n    setup();\n    LogPrintf("bar in dashd\\n");\n}\n'
BAZ_BASE = "void baz() {\n    go();\n}\n"
BAZ_U = "void baz() {\n    go();\n    int x = 1;\n    process(x);\n    finalize();\n}\n"
BAZ_D = "void baz() {\n    go();\n    int x = 2;\n    process(x);\n    finalize();\n}\n"


def build_fixture(root):
    bit = RepoBuilder(os.path.join(root, "bitcoin"), branch="master")
    base = {"src/foo.cpp": FOO_BASE, "src/bar.cpp": BAR_BASE, "src/baz.cpp": BAZ_BASE}
    bit.commit("initial", base)
    # PR #100: foo change, merged no-ff
    bit.checkout_new("pr100")
    bit.commit("foo: return 2", {"src/foo.cpp": FOO_NEW})
    bit.checkout("master")
    bit.merge_no_ff("Merge bitcoin/bitcoin#100: refactor foo", "pr100")
    # PR #200: bar (token-map identical) + baz (different)
    bit.checkout_new("pr200")
    bit.commit("bar+baz", {"src/bar.cpp": BAR_NEW, "src/baz.cpp": BAZ_U})
    bit.checkout("master")
    bit.merge_no_ff("Merge bitcoin/bitcoin#200: extend bar", "pr200")

    dash = RepoBuilder(os.path.join(root, "dash"), branch="develop")
    dbase = dash.commit("initial", base)
    dash.commit("Merge bitcoin/bitcoin#100: refactor foo", {"src/foo.cpp": FOO_NEW})
    dash.commit("Merge bitcoin/bitcoin#200: extend bar",
                {"src/bar.cpp": BAR_NEW_DASH, "src/baz.cpp": BAZ_D})
    head = dash.commit("backport: adapt evo for bitcoin#200",
                       {"src/evo/special.cpp": "void special() {}\n"})
    return dash.path, bit.path, head, dbase


def run_generate(root):
    dpath, bpath, head, base = build_fixture(root)
    dash = GitRepo(dpath)
    bitcoin = GitRepo(bpath)
    return generate(dash, bitcoin, "PastaPastaPasta/dash", 50, head,
                    "develop", base, "2020-01-01T00:00:00Z", "fixture/test",
                    default_matcher(), upstream_branch="master")


def run_gobyte_generate(root, use_sha=False):
    upstream = RepoBuilder(os.path.join(root, "dash-upstream"), branch="develop")
    upstream_base = "void log_message() {\n}\n"
    upstream.commit("initial", {"src/node.cpp": upstream_base})
    upstream.checkout_new("pr7352")
    upstream.commit("replace daemon name", {
        "src/node.cpp": "void log_message() {\n    LogPrintf(\"Dash Core\");\n}\n"
    })
    upstream.checkout("develop")
    upstream_sha = upstream.merge_no_ff(
        "Merge dashpay/dash#7352: daemon naming", "pr7352"
    )

    target = RepoBuilder(os.path.join(root, "gobyte"), branch="develop")
    target_base = target.commit("initial", {"src/node.cpp": upstream_base})
    reference = f"Dash {upstream_sha[:12]}" if use_sha else "Dash #7352"
    head = target.commit(f"backport: {reference}", {
        "src/node.cpp": "void log_message() {\n    LogPrintf(\"GoByte Core\");\n}\n"
    })
    matcher = default_matcher("dashpay/dash", "gobytecoin/gobyte")
    return generate(
        GitRepo(target.path), GitRepo(upstream.path), "gobytecoin/gobyte", 202,
        head, "develop", target_base, "2020-01-01T00:00:00Z", "fixture/test",
        matcher, upstream_branch="develop", upstream_repo="dashpay/dash",
    )


class TestE2EGolden(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.manifest = run_generate(self.root)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_valid(self):
        ok, errs = validate_manifest(self.manifest)
        self.assertTrue(ok, f"invalid: {errs}")

    def test_two_groups_ok(self):
        self.assertEqual(self.manifest["summary"]["groups_total"], 2)
        self.assertEqual(self.manifest["summary"]["groups_ok"], 2)

    def test_classes(self):
        c = self.manifest["summary"]["counts"]
        # foo: identical(raw_equal); bar: identical(token-map); baz: different;
        # evo supplement: dash-only
        self.assertEqual(c["identical"], 2)
        self.assertEqual(c["different"], 1)
        self.assertEqual(c["dash_only"], 1)

    def test_token_map_identical_raw_unequal(self):
        g200 = next(g for g in self.manifest["groups"] if g["key"] == "bitcoin#200")
        bar = next(d for d in g200["differences"]
                   if d.get("dash_path") == "src/bar.cpp")
        self.assertEqual(bar["class"], "identical")
        self.assertFalse(bar["raw_equal"])

    def test_supplement_dash_only(self):
        g200 = next(g for g in self.manifest["groups"] if g["key"] == "bitcoin#200")
        supp = [d for d in g200["differences"] if d["role"] == "supplement"]
        self.assertEqual(len(supp), 1)
        self.assertEqual(supp[0]["class"], "dash-only")
        self.assertEqual(supp[0]["dash_path"], "src/evo/special.cpp")

    def test_upstream_verified(self):
        for g in self.manifest["groups"]:
            self.assertTrue(g["upstream"]["verified"])
            self.assertRegex(g["upstream"]["merge_sha"], r"^[0-9a-f]{40}$")

    def test_golden_byte_identical(self):
        got = canonical_json(self.manifest)
        if os.environ.get("BD_UPDATE_GOLDEN"):
            _GOLDEN.parent.mkdir(parents=True, exist_ok=True)
            _GOLDEN.write_text(got)
        self.assertTrue(_GOLDEN.exists(), "golden missing; run with BD_UPDATE_GOLDEN=1")
        self.assertEqual(got, _GOLDEN.read_text(),
                         "manifest diverged from golden (behavior change?)")


class TestGoBytePort(unittest.TestCase):
    def test_dash_upstream_and_gobyte_target_end_to_end(self):
        root = tempfile.mkdtemp()
        try:
            manifest = run_gobyte_generate(root)
            ok, errs = validate_manifest(manifest)
            self.assertTrue(ok, f"invalid: {errs}")
            self.assertEqual(manifest["source"]["repo"], "gobytecoin/gobyte")
            group = manifest["groups"][0]
            self.assertEqual(group["key"], "dash#7352")
            self.assertTrue(group["upstream"]["verified"])
            self.assertEqual(group["differences"][0]["class"], "identical")
            self.assertFalse(group["differences"][0]["raw_equal"])
            self.assertEqual(
                group["differences"][0]["upstream_hunk"]["added_norm"],
                [' LogPrintf("GoByte Core");'],
            )
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_dash_commit_sha_reference_end_to_end(self):
        root = tempfile.mkdtemp()
        try:
            manifest = run_gobyte_generate(root, use_sha=True)
            ok, errs = validate_manifest(manifest)
            self.assertTrue(ok, f"invalid: {errs}")
            group = manifest["groups"][0]
            self.assertTrue(group["key"].startswith("dash:"))
            self.assertEqual(group["upstream"]["resolution_method"], "commit-sha")
            self.assertTrue(group["upstream"]["verified"])
            self.assertEqual(group["differences"][0]["class"], "identical")
        finally:
            shutil.rmtree(root, ignore_errors=True)


class TestDeterminism(unittest.TestCase):
    def test_two_runs_byte_identical(self):
        r1 = tempfile.mkdtemp()
        r2 = tempfile.mkdtemp()
        try:
            m1 = canonical_json(run_generate(r1))
            m2 = canonical_json(run_generate(r2))
            self.assertEqual(m1, m2)
        finally:
            shutil.rmtree(r1, ignore_errors=True)
            shutil.rmtree(r2, ignore_errors=True)


class TestEStates(unittest.TestCase):
    def test_unmapped_and_unresolved_and_binary(self):
        root = tempfile.mkdtemp()
        try:
            bit = RepoBuilder(os.path.join(root, "bitcoin"), branch="master")
            bit.commit("initial", {"src/foo.cpp": FOO_BASE})
            bit.checkout_new("pr100")
            bit.commit("foo", {"src/foo.cpp": FOO_NEW})
            bit.checkout("master")
            bit.merge_no_ff("Merge bitcoin/bitcoin#100: refactor foo", "pr100")

            dash = RepoBuilder(os.path.join(root, "dash"), branch="develop")
            base = dash.commit("initial", {"src/foo.cpp": FOO_BASE})
            # mapped + resolvable
            dash.commit("Merge bitcoin/bitcoin#100: refactor foo",
                        {"src/foo.cpp": FOO_NEW})
            # mapped but no upstream merge -> E1 upstream-unresolved
            dash.commit("Merge bitcoin/bitcoin#999: ghost", {"src/foo.cpp": FOO_BASE})
            # unmapped local commit
            head = dash.commit("chore: local only change",
                               {"src/foo.cpp": FOO_NEW})

            m = generate(GitRepo(dash.path), GitRepo(bit.path),
                         "PastaPastaPasta/dash", 7, head, "develop", base,
                         "2020-01-01T00:00:00Z", "fixture/test",
                         default_matcher(), upstream_branch="master")
            ok, errs = validate_manifest(m)
            self.assertTrue(ok, errs)
            states = {g["key"]: g["state"] for g in m["groups"]}
            self.assertEqual(states["bitcoin#100"], "ok")
            self.assertEqual(states["bitcoin#999"], "upstream-unresolved")
            self.assertTrue(any(s == "unmapped" for s in states.values()))
            self.assertEqual(m["run"]["state"], "partial")
        finally:
            shutil.rmtree(root, ignore_errors=True)


    def test_binary_skipped(self):
        root = tempfile.mkdtemp()
        try:
            bit = RepoBuilder(os.path.join(root, "bitcoin"), branch="master")
            bit.commit("initial", {"src/foo.cpp": FOO_BASE})
            bit.checkout_new("pr100")
            bit.commit_binary("add blob", "data/logo.png", bytes(range(256)) * 4)
            bit.checkout("master")
            bit.merge_no_ff("Merge bitcoin/bitcoin#100: add blob", "pr100")

            dash = RepoBuilder(os.path.join(root, "dash"), branch="develop")
            base = dash.commit("initial", {"src/foo.cpp": FOO_BASE})
            head = dash.commit_binary(
                "Merge bitcoin/bitcoin#100: add blob", "data/logo.png",
                bytes(range(256)) * 4)

            m = generate(GitRepo(dash.path), GitRepo(bit.path),
                         "PastaPastaPasta/dash", 8, head, "develop", base,
                         "2020-01-01T00:00:00Z", "fixture/test",
                         default_matcher(), upstream_branch="master")
            g = m["groups"][0]
            skipped = [f for f in g["files"] if f["state"] == "skipped-binary"]
            self.assertTrue(skipped, "expected a skipped-binary file record")
        finally:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
