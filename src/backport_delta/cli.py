"""Command-line interface for backport-delta.

Subcommands:

* ``report``  — generate a manifest + evidence-only static report (r1) for a
  backport PR. Offline mode (``--target-mirror``/``--upstream-mirror``/``--head``/
  ``--base``) skips the network; online mode fetches via ``gh`` metadata +
  git transport (metadata only, never patch content — D7).
* ``render``  — render an existing manifest (+ optional validated annotations)
  to HTML.
* ``validate-manifest`` / ``validate-annotations`` — run the validators.

Invoke as ``python3 -m backport_delta ...`` (with ``scripts/`` on PYTHONPATH),
or ``cd scripts && python3 -m backport_delta ...``.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from typing import Optional

from . import __version__
from .config import default_matcher
from .generate import generate
from .gitutil import GitError, GitRepo, remote_url_for, validate_repo_slug
from .manifest import canonical_json, write_manifest
from .renderer import render_html
from .siteindex import build_index, scan_reports
from .validator import validate_annotations, validate_manifest

_REPO_PR_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+)#(\d+)$")
_SHA40 = re.compile(r"^[0-9a-f]{40}$")


def _read_text(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _tool_version() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    try:
        out = subprocess.run(
            ["git", "-C", here, "rev-parse", "HEAD"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8")
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except OSError:
        pass
    return f"backport-delta/{__version__}"


def _safe_repo_dir(slug: str) -> str:
    validate_repo_slug(slug)
    return slug.replace("/", "-").lower()


def _upstream_defaults(target_repo: str, upstream_repo: Optional[str] = None,
                       upstream_branch: Optional[str] = None):
    repo = upstream_repo or (
        "dashpay/dash" if target_repo.lower() == "gobytecoin/gobyte"
        else "bitcoin/bitcoin"
    )
    branch = upstream_branch or (
        "develop" if repo == "dashpay/dash" else "master"
    )
    return repo, branch


def _load_matcher(path: str, upstream_repo: str, target_repo: str) -> dict:
    m = default_matcher(upstream_repo, target_repo)
    if path:
        with open(path, encoding="utf-8") as fh:
            override = json.load(fh)
        m.update(override)
    return m


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------

def cmd_report(args) -> int:
    m = _REPO_PR_RE.match(args.target)
    if not m:
        print(f"error: target must be owner/repo#N, got {args.target!r}", file=sys.stderr)
        return 2
    slug, pr = m.group(1), int(m.group(2))
    upstream_repo, upstream_branch = _upstream_defaults(
        slug, args.upstream_repo, args.upstream_branch
    )
    matcher = _load_matcher(args.token_map, upstream_repo, slug)
    generated_at = args.generated_at or _now_iso()
    gen_version = args.generator_version or _tool_version()

    if args.target_mirror:
        target = GitRepo(args.target_mirror)
        upstream = GitRepo(args.upstream_mirror) if args.upstream_mirror else None
        head_sha = args.head
        base_branch = args.base_branch
        base_sha = args.base
        if not (head_sha and base_sha and base_branch):
            print("error: offline mode needs --head, --base, --base-branch",
                  file=sys.stderr)
            return 2
    else:
        try:
            target, upstream, head_sha, base_branch, base_sha = _fetch_online(
                slug, pr, args.cache_dir, upstream_repo, upstream_branch)
        except (GitError, RuntimeError) as e:
            print(f"error: fetch failed: {e}", file=sys.stderr)
            return 1

    if not _SHA40.match(head_sha or ""):
        print(f"error: head SHA must be 40-hex, got {head_sha!r}", file=sys.stderr)
        return 2

    manifest = generate(
        target, upstream, slug, pr, head_sha, base_branch, base_sha,
        generated_at, gen_version, matcher,
        upstream_branch=upstream_branch,
        base_sha_status=("verified" if _SHA40.match(base_sha) else "abbreviated-as-recorded"),
        upstream_repo=upstream_repo,
    )

    ok, errs = validate_manifest(manifest)
    if not ok:
        print("error: generated manifest failed validation:", file=sys.stderr)
        for e in errs:
            print("  " + e, file=sys.stderr)
        return 1

    out_root = args.out or "reports"
    out_dir = os.path.join(out_root, _safe_repo_dir(slug), f"pr-{pr}", head_sha)
    r1 = os.path.join(out_dir, "r1")
    os.makedirs(r1, exist_ok=True)
    write_manifest(manifest, os.path.join(out_dir, "manifest.json"))
    with open(os.path.join(r1, "index.html"), "w", encoding="utf-8") as fh:
        fh.write(render_html(manifest, None, "none present"))
    _write_index_json(out_root, slug, pr, head_sha, generated_at)

    print(f"wrote {os.path.join(out_dir, 'manifest.json')}")
    print(f"wrote {os.path.join(r1, 'index.html')}")
    print(f"run.state={manifest['run']['state']} "
          f"groups={manifest['summary']['groups_total']} "
          f"counts={manifest['summary']['counts']}")
    return 0


def _write_index_json(out_root, slug, pr, head_sha, generated_at):
    path = os.path.join(out_root, _safe_repo_dir(slug), f"pr-{pr}", "index.json")
    data = {"repo": slug, "pr": pr, "heads": []}
    if os.path.exists(path):
        try:
            data = json.loads(_read_text(path))
        except (OSError, ValueError):
            pass
    heads = data.setdefault("heads", [])
    entry = next((h for h in heads if h.get("sha") == head_sha), None)
    if entry is None:
        heads.append({"sha": head_sha, "generated_at": generated_at,
                      "revisions": ["r1"]})
    else:
        entry["generated_at"] = generated_at
        if "r1" not in entry.get("revisions", []):
            entry.setdefault("revisions", []).append("r1")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(canonical_json(data))


def _fetch_online(slug, pr, cache_dir, upstream_repo, upstream_branch):
    cache = cache_dir or os.path.expanduser("~/.cache/backport-delta/mirrors")
    meta = subprocess.run(
        ["gh", "api", f"repos/{slug}/pulls/{pr}"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
    if meta.returncode != 0:
        raise RuntimeError(f"gh api failed: {meta.stderr.strip()}")
    info = json.loads(meta.stdout)
    base_branch = info["base"]["ref"]
    head_sha = info["head"]["sha"]

    target_dir = os.path.join(cache, _safe_repo_dir(slug) + ".git")
    target = GitRepo(target_dir)
    target.init_bare()
    target.fetch(remote_url_for(slug), f"+refs/heads/{base_branch}:refs/heads/{base_branch}")
    target.fetch(remote_url_for(slug), f"+refs/pull/{pr}/head:refs/pull/{pr}/head")

    upstream_dir = os.path.join(cache, _safe_repo_dir(upstream_repo) + ".git")
    upstream = GitRepo(upstream_dir)
    upstream.init_bare()
    upstream.fetch(remote_url_for(upstream_repo),
                  f"+refs/heads/{upstream_branch}:refs/heads/{upstream_branch}")

    if info.get("merged_at"):
        merge_sha = info.get("merge_commit_sha")
        if not isinstance(merge_sha, str) or not _SHA40.match(merge_sha):
            raise RuntimeError("merged PR metadata lacks a valid merge commit SHA")
        base_ref = target.parent(merge_sha, 1)
    else:
        base_ref = base_branch

    base_sha = target.merge_base(base_ref, head_sha)
    return target, upstream, head_sha, base_branch, base_sha


# ---------------------------------------------------------------------------
# render / validate
# ---------------------------------------------------------------------------

def cmd_render(args) -> int:
    manifest = json.loads(_read_text(args.manifest))
    ok, errs = validate_manifest(manifest)
    if not ok:
        print("error: manifest invalid:", file=sys.stderr)
        for e in errs:
            print("  " + e, file=sys.stderr)
        return 1

    annotations = None
    status = "none present"
    if args.annotations:
        annotations = json.loads(_read_text(args.annotations))
        aok, aerrs = validate_annotations(annotations, manifest)
        if not aok:
            print("annotations rejected (E6); rendering evidence-only:", file=sys.stderr)
            for e in aerrs:
                print("  " + e, file=sys.stderr)
            annotations = None
            status = "rejected: " + (aerrs[0] if aerrs else "invalid")
        else:
            status = f"loaded ({len(annotations.get('annotations', []))} annotations)"

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write(render_html(manifest, annotations, status))
    print(f"wrote {args.out} ({status})")
    return 0


def cmd_validate_manifest(args) -> int:
    manifest = json.loads(_read_text(args.manifest))
    ok, errs = validate_manifest(manifest)
    for e in errs:
        print(e)
    print("VALID" if ok else "INVALID")
    return 0 if ok else 1


def cmd_validate_annotations(args) -> int:
    manifest = json.loads(_read_text(args.manifest))
    annotations = json.loads(_read_text(args.annotations))
    ok, errs = validate_annotations(annotations, manifest)
    for e in errs:
        print(e)
    print("VALID" if ok else "REJECTED")
    return 0 if ok else 1


def cmd_build_index(args) -> int:
    entries = scan_reports(args.root)
    generated_at = args.generated_at or (None if args.no_timestamp else _now_iso())
    out_path = build_index(args.root, generated_at)
    print(f"wrote {out_path} ({len(entries)} report(s))")
    for e in entries:
        state = e["run_state"] if e["manifest_available"] else "no-manifest"
        print(f"  {e['repo'] or e['repo_dir']}#{e['pr']} @ {e['head_sha']} "
              f"[{state}]")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="backport-delta",
                                description="Deterministic upstream-to-target backport diff-of-diffs.")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("report", help="generate manifest + evidence-only report")
    r.add_argument("target", help="owner/repo#PR, e.g. gobytecoin/gobyte#202")
    r.add_argument("--out", default="reports")
    r.add_argument("--target-mirror", "--dash-mirror", dest="target_mirror",
                   help="offline: path to target repository mirror")
    r.add_argument("--upstream-mirror", "--bitcoin-mirror", dest="upstream_mirror",
                   help="offline: path to upstream repository mirror")
    r.add_argument("--head", help="offline: 40-hex head SHA")
    r.add_argument("--base", help="offline: base SHA")
    r.add_argument("--base-branch", help="offline: base branch name")
    r.add_argument("--upstream-repo", choices=("dashpay/dash", "bitcoin/bitcoin"),
                   help="supported upstream repository (inferred from target by default)")
    r.add_argument("--upstream-branch",
                   help="upstream branch (GoByte defaults to develop)")
    r.add_argument("--cache-dir", help="mirror cache dir (online mode)")
    r.add_argument("--token-map", help="JSON file overriding matcher config")
    r.add_argument("--generated-at", help="override generated_at (determinism/testing)")
    r.add_argument("--generator-version", help="override tooling version")
    r.set_defaults(func=cmd_report)

    d = sub.add_parser("render", help="render a manifest to HTML")
    d.add_argument("--manifest", required=True)
    d.add_argument("--annotations")
    d.add_argument("--out", required=True)
    d.set_defaults(func=cmd_render)

    vm = sub.add_parser("validate-manifest")
    vm.add_argument("--manifest", required=True)
    vm.set_defaults(func=cmd_validate_manifest)

    va = sub.add_parser("validate-annotations")
    va.add_argument("--manifest", required=True)
    va.add_argument("--annotations", required=True)
    va.set_defaults(func=cmd_validate_annotations)

    bi = sub.add_parser("build-index",
                        help="generate a static index.html for a report tree")
    bi.add_argument("--root", default="site",
                    help="report tree root to scan and index (default: site)")
    bi.add_argument("--generated-at", help="override index generated timestamp")
    bi.add_argument("--no-timestamp", action="store_true",
                    help="omit the index generated timestamp (fully reproducible)")
    bi.set_defaults(func=cmd_build_index)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)
