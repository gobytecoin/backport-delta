import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from backport_delta.cli import main
from backport_delta.tests.test_e2e import build_fixture

_REPO = Path(__file__).resolve().parents[3]
_EX = _REPO / "docs" / "backport-diff-visualizer" / "examples"


class TestReportOffline(unittest.TestCase):
    def test_report_offline_writes_outputs(self):
        root = tempfile.mkdtemp()
        try:
            dpath, bpath, head, base = build_fixture(root)
            out = os.path.join(root, "reports")
            rc = main([
                "report", "PastaPastaPasta/dash#50",
                "--target-mirror", dpath, "--upstream-mirror", bpath,
                "--head", head, "--base", base, "--base-branch", "develop",
                "--out", out, "--generated-at", "2020-01-01T00:00:00Z",
                "--generator-version", "fixture/test",
            ])
            self.assertEqual(rc, 0)
            d = os.path.join(out, "pastapastapasta-dash", "pr-50", head)
            self.assertTrue(os.path.exists(os.path.join(d, "manifest.json")))
            self.assertTrue(os.path.exists(os.path.join(d, "r1", "index.html")))
            idx = os.path.join(out, "pastapastapasta-dash", "pr-50", "index.json")
            self.assertTrue(os.path.exists(idx))
            data = json.loads(Path(idx).read_text(encoding="utf-8"))
            self.assertEqual(data["heads"][0]["sha"], head)
        finally:
            shutil.rmtree(root, ignore_errors=True)


class TestRenderCli(unittest.TestCase):
    def test_render_rejects_bad_annotations_but_renders_evidence(self):
        root = tempfile.mkdtemp()
        try:
            manifest = _EX / "manifest.pr50.json"
            bad = os.path.join(root, "bad.json")
            annot = json.loads((_EX / "annotations.claude.pr50.json").read_text())
            annot["annotations"][0]["difference_id"] = "bd1:0000000000000000"
            Path(bad).write_text(json.dumps(annot), encoding="utf-8")
            out = os.path.join(root, "out.html")
            rc = main(["render", "--manifest", str(manifest),
                       "--annotations", bad, "--out", out])
            self.assertEqual(rc, 0)  # evidence still renders
            html = Path(out).read_text(encoding="utf-8")
            self.assertIn("bd-manifest", html)
            # annotations island should be null (rejected overlay)
            self.assertIn('id="bd-annotations">null<', html)
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_report_defaults_to_gobyte_and_dash_develop(self):
        from backport_delta.cli import _upstream_defaults, build_parser
        from backport_delta.config import default_matcher
        args = build_parser().parse_args(["report", "gobytecoin/gobyte#1"])
        upstream_repo, upstream_branch = _upstream_defaults(
            "gobytecoin/gobyte", args.upstream_repo, args.upstream_branch
        )
        self.assertEqual(upstream_repo, "dashpay/dash")
        self.assertEqual(upstream_branch, "develop")
        self.assertEqual(
            default_matcher(upstream_repo, "gobytecoin/gobyte")["token_map"],
            [
                {"from": "dashd", "to": "gobyted"},
                {"from": "Dash Core", "to": "GoByte Core"},
            ],
        )
        self.assertEqual(
            default_matcher(upstream_repo, "gobytecoin/gobyte")["token_map_version"],
            "bd-tokenmap/gobyte-1",
        )
        self.assertEqual(
            _upstream_defaults("dashpay/dash"), ("bitcoin/bitcoin", "master")
        )

    def test_validate_manifest_cli(self):
        rc = main(["validate-manifest", "--manifest", str(_EX / "manifest.pr50.json")])
        self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
