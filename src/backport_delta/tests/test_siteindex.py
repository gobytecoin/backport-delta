"""Tests for the static site index generator."""

import json
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from backport_delta.cli import main
from backport_delta.siteindex import build_index, render_index_html, scan_reports
from backport_delta.tests.test_e2e import build_fixture


def _make_report(root):
    """Generate one real offline report into ``root`` and return its head SHA."""
    fixture_root = tempfile.mkdtemp()
    try:
        dpath, bpath, head, base = build_fixture(fixture_root)
        rc = main([
            "report", "PastaPastaPasta/dash#50",
            "--target-mirror", dpath, "--upstream-mirror", bpath,
            "--head", head, "--base", base, "--base-branch", "develop",
            "--out", root, "--generated-at", "2020-01-01T00:00:00Z",
            "--generator-version", "fixture/test",
        ])
        assert rc == 0
        return head
    finally:
        shutil.rmtree(fixture_root, ignore_errors=True)


class TestSiteIndex(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.head = _make_report(self.root)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_scan_finds_report(self):
        entries = scan_reports(self.root)
        self.assertEqual(len(entries), 1)
        e = entries[0]
        self.assertEqual(e["repo"], "PastaPastaPasta/dash")
        self.assertEqual(e["pr"], 50)
        self.assertEqual(e["head_sha"], self.head)
        self.assertEqual(e["generated_at"], "2020-01-01T00:00:00Z")
        self.assertTrue(e["manifest_available"])
        self.assertEqual(e["run_state"], "ok")
        self.assertIsNotNone(e["report_path"])

    def test_build_index_writes_html(self):
        out = build_index(self.root, generated_at="2020-01-02T00:00:00Z")
        self.assertEqual(out, os.path.join(self.root, "index.html"))
        html = Path(out).read_text(encoding="utf-8")
        self.assertIn("Deterministic Dash Core → GoByte Core", html)
        # Exact head SHA is present and linked report path resolves on disk.
        self.assertIn(self.head, html)
        self.assertIn("PastaPastaPasta/dash", html)
        self.assertIn("open report", html)
        m = re.search(r'href="([^"]*r1/index\.html)"', html)
        self.assertTrue(m)
        self.assertTrue(os.path.exists(os.path.join(self.root, m.group(1))))
        # Fully static: no executable script element in the index.
        self.assertNotIn("<script", html)

    def test_only_count_label_uses_target_brand(self):
        entry = scan_reports(self.root)[0]
        entry["repo"] = "gobytecoin/gobyte"
        html = render_index_html([entry])
        self.assertIn("GoByte-only", html)
        self.assertNotIn("dash-only", html)

    def test_index_immutable_layout_preserved(self):
        # Building the index must not disturb the per-head report tree.
        report = os.path.join(self.root, "pastapastapasta-dash", "pr-50",
                              self.head, "manifest.json")
        before = Path(report).read_text(encoding="utf-8")
        build_index(self.root)
        after = Path(report).read_text(encoding="utf-8")
        self.assertEqual(before, after)

    def test_cli_build_index(self):
        rc = main(["build-index", "--root", self.root, "--no-timestamp"])
        self.assertEqual(rc, 0)
        self.assertTrue(os.path.exists(os.path.join(self.root, "index.html")))


class TestSiteIndexHonesty(unittest.TestCase):
    def test_missing_manifest_renders_honestly(self):
        root = tempfile.mkdtemp()
        try:
            # A head directory with an index.json but no manifest.json.
            head = "a" * 40
            pr_dir = os.path.join(root, "someowner-repo", "pr-9")
            os.makedirs(os.path.join(pr_dir, head), exist_ok=True)
            with open(os.path.join(pr_dir, "index.json"), "w") as fh:
                json.dump({"repo": "someowner/repo", "pr": 9,
                           "heads": [{"sha": head,
                                      "generated_at": "2020-01-01T00:00:00Z"}]}, fh)
            entries = scan_reports(root)
            self.assertEqual(len(entries), 1)
            self.assertFalse(entries[0]["manifest_available"])
            html = render_index_html(entries)
            self.assertIn("manifest unavailable", html)
            self.assertIn(head, html)
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_empty_root(self):
        root = tempfile.mkdtemp()
        try:
            self.assertEqual(scan_reports(root), [])
            html = render_index_html([])
            self.assertIn("No reports generated yet", html)
        finally:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
