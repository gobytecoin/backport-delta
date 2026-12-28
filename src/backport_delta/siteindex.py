"""Static landing/index generator for a tree of generated backport-delta reports.

This scans a report root (the ``site/`` tree, or any ``--out`` root produced by
``backport-delta report``) and renders a single, fully static ``index.html``
that lists every generated per-head report with:

* repo (linked to GitHub) and PR (linked to the PR),
* the exact 40-hex head SHA the report pins,
* the ``generated_at`` timestamp recorded in the manifest,
* the run state and per-class difference counts,
* a link to the immutable per-head report (``r1/index.html``).

Design constraints (mirrors the report renderer):

* **Fully static.** The index is server-side rendered here in Python; the
  emitted page contains *no* JavaScript and *no* external fonts/scripts/styles,
  so GitHub Pages serves inert HTML with nothing to execute.
* **Single escaping choke point.** Every dynamic string reaches the HTML
  through :func:`backport_delta.renderer.esc` (``html.escape(quote=True)``).
* **Immutable report layout preserved.** This never rewrites or moves the
  per-head ``<repo>/pr-<n>/<head>/`` directories or their ``manifest.json`` /
  ``r1/index.html``; it only reads them and writes ``index.html`` at the root.
"""

from __future__ import annotations

import json
import os
from typing import List, Optional

from . import __version__
from .renderer import esc, target_name

_COUNT_KEYS = ("identical", "different", "upstream_only", "dash_only", "unmapped")


def _read_json(path: str):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _github_repo_url(slug: str) -> Optional[str]:
    # Only linkify a well-formed owner/repo slug.
    if slug and slug.count("/") == 1 and all(
        part and all(c.isalnum() or c in "._-" for c in part)
        for part in slug.split("/")
    ):
        return f"https://github.com/{slug}"
    return None


def scan_reports(root: str) -> List[dict]:
    """Scan ``root`` for generated reports.

    Returns one entry dict per (repo, pr, head), sorted deterministically by
    (repo, pr, generated_at, head_sha). Entries render honestly even when a
    manifest is missing or unreadable (``manifest_available: False``).
    """
    entries: List[dict] = []
    if not os.path.isdir(root):
        return entries

    for repo_dir in sorted(os.listdir(root)):
        repo_path = os.path.join(root, repo_dir)
        if not os.path.isdir(repo_path):
            continue
        for pr_dir in sorted(os.listdir(repo_path)):
            if not pr_dir.startswith("pr-"):
                continue
            pr_path = os.path.join(repo_path, pr_dir)
            if not os.path.isdir(pr_path):
                continue
            index_json = _read_json(os.path.join(pr_path, "index.json")) or {}
            slug = index_json.get("repo")
            try:
                pr_num = int(pr_dir[len("pr-"):])
            except ValueError:
                pr_num = None

            # Prefer the recorded head order from index.json; fall back to any
            # head-sha directories actually present on disk.
            heads = index_json.get("heads")
            if not heads:
                heads = [
                    {"sha": name}
                    for name in sorted(os.listdir(pr_path))
                    if os.path.isdir(os.path.join(pr_path, name))
                ]

            for head in heads:
                sha = head.get("sha")
                if not sha:
                    continue
                head_path = os.path.join(pr_path, sha)
                manifest = _read_json(os.path.join(head_path, "manifest.json"))
                entry = _build_entry(
                    root, repo_dir, pr_dir, slug, pr_num, sha, head, manifest
                )
                entries.append(entry)

    entries.sort(key=lambda e: (
        e["repo"] or e["repo_dir"],
        e["pr"] if e["pr"] is not None else -1,
        e["generated_at"] or "",
        e["head_sha"],
    ))
    return entries


def _build_entry(root, repo_dir, pr_dir, slug, pr_num, sha, head, manifest) -> dict:
    rel_report = os.path.join(repo_dir, pr_dir, sha, "r1", "index.html")
    report_exists = os.path.exists(os.path.join(root, rel_report))
    entry = {
        "repo_dir": repo_dir,
        "repo": slug,
        "pr": pr_num,
        "head_sha": sha,
        "generated_at": head.get("generated_at"),
        "report_path": rel_report if report_exists else None,
        "manifest_available": manifest is not None,
        "run_state": None,
        "run_error": None,
        "groups_total": None,
        "groups_ok": None,
        "groups_unmapped": None,
        "groups_unresolved": None,
        "counts": {k: None for k in _COUNT_KEYS},
    }
    if manifest is not None:
        src = manifest.get("source", {})
        entry["repo"] = src.get("repo") or slug
        if isinstance(src.get("pr"), int):
            entry["pr"] = src["pr"]
        run = manifest.get("run", {})
        entry["run_state"] = run.get("state")
        if run.get("error_code"):
            entry["run_error"] = f"{run.get('error_code')}: {run.get('error_detail', '')}"
        entry["generated_at"] = run.get("generated_at") or entry["generated_at"]
        summ = manifest.get("summary", {})
        entry["groups_total"] = summ.get("groups_total")
        entry["groups_ok"] = summ.get("groups_ok")
        entry["groups_unmapped"] = summ.get("groups_unmapped")
        entry["groups_unresolved"] = summ.get("groups_upstream_unresolved")
        counts = summ.get("counts", {})
        for k in _COUNT_KEYS:
            entry["counts"][k] = counts.get(k)
    return entry


# ---------------------------------------------------------------------------
# Rendering (static, no JS)
# ---------------------------------------------------------------------------

_CSS = """
:root{--bg:#fff;--fg:#1a1a1a;--muted:#666;--line:#ddd;--card:#fafafa;
--ok:#1f8a3b;--partial:#b9770e;--error:#c0392b;--chip:#eee;}
@media (prefers-color-scheme:dark){:root{--bg:#121212;--fg:#e8e8e8;--muted:#9aa;
--line:#333;--card:#1c1c1c;--chip:#2a2a2a;}}
*{box-sizing:border-box}
body{margin:0;font:14px/1.5 -apple-system,Segoe UI,Roboto,sans-serif;
color:var(--fg);background:var(--bg)}
code{font-family:ui-monospace,SFMono-Regular,Menlo,monospace}
header{padding:16px 20px;border-bottom:1px solid var(--line)}
h1{margin:0 0 4px;font-size:20px}
.muted{color:var(--muted)}
main{padding:16px 20px;overflow-x:auto}
table{border-collapse:collapse;width:100%;min-width:900px}
th,td{border-bottom:1px solid var(--line);padding:8px 10px;text-align:left;
vertical-align:top;font-size:13px}
th{background:var(--card);position:sticky;top:0}
tr:hover td{background:var(--card)}
code.sha{word-break:break-all}
.state{font-weight:bold}
.state.ok{color:var(--ok)}.state.partial{color:var(--partial)}
.state.error{color:var(--error)}
.counts span{display:inline-block;margin-right:8px;white-space:nowrap}
.na{color:var(--muted);font-style:italic}
a{color:inherit}
footer{padding:12px 20px;border-top:1px solid var(--line);color:var(--muted);
font-size:12px}
"""


def _counts_cell(entry: dict) -> str:
    if not entry["manifest_available"]:
        return '<span class="na">manifest unavailable</span>'
    labels = [
        ("identical", "=", "identical"),
        ("different", "Δ", "different"),
        ("upstream_only", "U", "upstream-only"),
        ("dash_only", "D", target_name(entry["repo"]) + "-only"),
        ("unmapped", "?", "unmapped"),
    ]
    parts = []
    for key, glyph, label in labels:
        val = entry["counts"].get(key)
        parts.append(f"<span>{esc(glyph)} {esc(0 if val is None else val)} "
                     f"{esc(label)}</span>")
    return '<span class="counts">' + "".join(parts) + "</span>"


def _groups_cell(entry: dict) -> str:
    if not entry["manifest_available"]:
        return '<span class="na">—</span>'
    return esc(
        f"{entry['groups_total']} total "
        f"({entry['groups_ok']} ok, {entry['groups_unmapped']} unmapped, "
        f"{entry['groups_unresolved']} unresolved)"
    )


def _state_cell(entry: dict) -> str:
    if not entry["manifest_available"]:
        return '<span class="na">no manifest</span>'
    state = entry["run_state"] or "unknown"
    cls = state if state in ("ok", "partial", "error") else ""
    html = f'<span class="state {esc(cls)}">{esc(state)}</span>'
    if entry["run_error"]:
        html += f'<div class="muted">{esc(entry["run_error"])}</div>'
    return html


def _repo_pr_cell(entry: dict) -> str:
    slug = entry["repo"] or entry["repo_dir"]
    repo_url = _github_repo_url(entry["repo"]) if entry["repo"] else None
    if repo_url:
        repo_html = f'<a href="{esc(repo_url)}">{esc(slug)}</a>'
    else:
        repo_html = esc(slug)
    pr = entry["pr"]
    if pr is not None and repo_url:
        pr_html = f'<a href="{esc(repo_url)}/pull/{esc(pr)}">PR #{esc(pr)}</a>'
    elif pr is not None:
        pr_html = f"PR #{esc(pr)}"
    else:
        pr_html = '<span class="na">PR ?</span>'
    return f"{repo_html}<br><span class=\"muted\">{pr_html}</span>"


def _report_cell(entry: dict) -> str:
    if entry["report_path"]:
        href = entry["report_path"].replace(os.sep, "/")
        return f'<a href="{esc(href)}">open report</a>'
    return '<span class="na">report missing</span>'


def _generated_cell(entry: dict) -> str:
    if entry["generated_at"]:
        return esc(entry["generated_at"])
    return '<span class="na">—</span>'


def render_index_html(entries: List[dict], generated_at: Optional[str] = None) -> str:
    rows = []
    for e in entries:
        rows.append(
            "<tr>"
            f"<td>{_repo_pr_cell(e)}</td>"
            f'<td><code class="sha">{esc(e["head_sha"])}</code></td>'
            f"<td>{_generated_cell(e)}</td>"
            f"<td>{_state_cell(e)}</td>"
            f"<td>{_groups_cell(e)}</td>"
            f"<td>{_counts_cell(e)}</td>"
            f"<td>{_report_cell(e)}</td>"
            "</tr>"
        )
    if not rows:
        body_rows = ('<tr><td colspan="7" class="na">'
                     'No reports generated yet.</td></tr>')
    else:
        body_rows = "\n".join(rows)

    gen_line = (f"Index generated {esc(generated_at)} · "
                if generated_at else "")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'">
<title>backport-delta · report index</title>
<style>{_CSS}</style>
</head>
<body>
<header>
  <h1>backport-delta report index</h1>
  <div class="muted">Deterministic Dash Core → GoByte Core backport diff-of-diffs reports.
  Each row pins one immutable per-head report.</div>
</header>
<main>
<table>
<thead>
<tr>
<th>Repo / PR</th><th>Head SHA</th><th>Generated</th><th>Run state</th>
<th>Groups</th><th>Difference counts</th><th>Report</th>
</tr>
</thead>
<tbody>
{body_rows}
</tbody>
</table>
</main>
<footer>{gen_line}{esc(len(entries))} report(s) · backport-delta {esc(__version__)}</footer>
</body>
</html>
"""


def build_index(root: str, generated_at: Optional[str] = None) -> str:
    """Scan ``root`` and write ``<root>/index.html``; return the written path."""
    entries = scan_reports(root)
    html = render_index_html(entries, generated_at)
    os.makedirs(root, exist_ok=True)
    out_path = os.path.join(root, "index.html")
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(html)
    return out_path
