#!/usr/bin/env python3
"""Hermetic smoke + determinism + rendered-JS check for CI and local use.

Runs entirely offline against synthetic git repositories built by the test
fixture (no network, no PR-supplied code). It:

1. generates a report offline via the CLI into a temp report tree,
2. builds the static landing index for that tree,
3. regenerates the same report and asserts the manifest is byte-identical
   (determinism), and
4. extracts the single executable ``<script>`` from the rendered report and,
   if ``node`` is available, runs ``node --check`` on it.

Exit code is non-zero on any failure. Intended to be invoked as
``PYTHONPATH=src python3 tools/ci_smoke.py``.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile

from backport_delta.cli import main
from backport_delta.manifest import canonical_json
from backport_delta.tests.test_e2e import build_fixture, run_generate


def _fail(msg: str) -> None:
    print(f"ci_smoke: FAIL: {msg}", file=sys.stderr)
    sys.exit(1)


def main_smoke() -> int:
    work = tempfile.mkdtemp(prefix="bd-ci-")
    try:
        fixture_root = os.path.join(work, "fixture")
        os.makedirs(fixture_root)
        dpath, bpath, head, base = build_fixture(fixture_root)
        site = os.path.join(work, "site")

        rc = main([
            "report", "PastaPastaPasta/dash#50",
            "--dash-mirror", dpath, "--bitcoin-mirror", bpath,
            "--head", head, "--base", base, "--base-branch", "develop",
            "--out", site, "--generated-at", "2020-01-01T00:00:00Z",
            "--generator-version", "ci/smoke",
        ])
        if rc != 0:
            _fail(f"report command returned {rc}")

        report_dir = os.path.join(site, "pastapastapasta-dash", "pr-50", head)
        manifest_path = os.path.join(report_dir, "manifest.json")
        html_path = os.path.join(report_dir, "r1", "index.html")
        for p in (manifest_path, html_path):
            if not os.path.exists(p):
                _fail(f"expected output missing: {p}")

        rc = main(["build-index", "--root", site, "--no-timestamp"])
        if rc != 0:
            _fail(f"build-index returned {rc}")
        if not os.path.exists(os.path.join(site, "index.html")):
            _fail("index.html not written")

        # Determinism at the assembly layer: two independent generations from
        # freshly built synthetic repos are byte-identical.
        m1 = canonical_json(run_generate(os.path.join(work, "det1")))
        m2 = canonical_json(run_generate(os.path.join(work, "det2")))
        if m1 != m2:
            _fail("non-deterministic manifest across two independent runs")

        # Deterministic regeneration through the full CLI: the same command
        # rerun against fresh mirrors yields a byte-identical manifest.
        site2 = os.path.join(work, "site2")
        fixture_root2 = os.path.join(work, "fixture2")
        os.makedirs(fixture_root2)
        dpath2, bpath2, head2, base2 = build_fixture(fixture_root2)
        if head2 != head:
            _fail("synthetic fixture head SHA not reproducible")
        rc = main([
            "report", "PastaPastaPasta/dash#50",
            "--dash-mirror", dpath2, "--bitcoin-mirror", bpath2,
            "--head", head2, "--base", base2, "--base-branch", "develop",
            "--out", site2, "--generated-at", "2020-01-01T00:00:00Z",
            "--generator-version", "ci/smoke",
        ])
        if rc != 0:
            _fail(f"second report command returned {rc}")
        with open(manifest_path, encoding="utf-8") as fh:
            first = fh.read()
        with open(os.path.join(site2, "pastapastapasta-dash", "pr-50", head2,
                               "manifest.json"), encoding="utf-8") as fh:
            second = fh.read()
        if first != second:
            _fail("CLI regeneration produced a non-identical manifest")

        # node --check on the single executable script in the rendered report.
        with open(html_path, encoding="utf-8") as fh:
            html = fh.read()
        scripts = re.findall(r"<script>(.*?)</script>", html, re.DOTALL)
        if len(scripts) != 1:
            _fail(f"expected exactly one executable <script>, found {len(scripts)}")
        if shutil.which("node"):
            js_path = os.path.join(work, "app.js")
            with open(js_path, "w", encoding="utf-8") as fh:
                fh.write(scripts[0])
            proc = subprocess.run(["node", "--check", js_path],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  encoding="utf-8")
            if proc.returncode != 0:
                _fail(f"node --check rejected rendered JS: {proc.stderr.strip()}")
            print("ci_smoke: node --check passed on rendered report JS")
        else:
            print("ci_smoke: node not found; skipping node --check")

        print("ci_smoke: OK (report, index, determinism, rendered JS)")
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main_smoke())
