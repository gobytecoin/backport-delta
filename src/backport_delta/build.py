"""Manifest assembly: turn resolved groups + extracted patches into the
canonical manifest dict (DESIGN §3.2.5-6, SCHEMA §1).

This layer is pure (no git): it takes already-extracted ``FilePatch`` lists
and produces the manifest object. The generator (generate.py) is responsible
for the git plumbing that feeds it. Keeping assembly pure makes the whole
difference/counts/ID pipeline unit-testable without a repository.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Dict, List, Optional, Tuple

from . import SCHEMA_VERSION
from .ids import IdAllocator, compute_base_id, raw_signature
from .matcher import (
    _mark_crossed,
    _norm_sig,
    _raw_sig,
    fraction_str,
    hunk_dict,
    _intraline,
    pair_files,
    pair_hunks,
)
from .model import ChangeBlock, FilePatch, Group
from .normalize import Normalizer

# A group's extracted sides.
GroupExtraction = Tuple[
    Group,
    List[FilePatch],                 # upstream primary files
    List[FilePatch],                 # target primary files
    List[Tuple[str, List[FilePatch]]],  # target supplements: (commit_sha, files)
]

_CLASS_TO_COUNT_KEY = {
    "identical": "identical",
    "different": "different",
    "upstream-only": "upstream_only",
    "dash-only": "dash_only",
    "unmapped": "unmapped",
}


def _target_command(sha: str, path: str) -> str:
    return (
        f"git diff-tree -r -M --no-color --unified=3 -p {sha}^ {sha} -- {path}"
    )


def _upstream_command(group: Group, path: str) -> str:
    if group.merge_sha:
        m = group.merge_sha
        return (
            f"git diff-tree -r -M --no-color --unified=3 -p {m}^1 {m} -- {path}"
        )
    if group.upstream_sha:
        return (
            f"git diff-tree -r -M --no-color --unified=3 -p "
            f"{group.upstream_sha}^1 {group.upstream_sha} -- {path}"
        )
    pr = group.upstream_pr
    pattern = f"^Merge {group.upstream_repo}#{pr}\\b"
    extra_pattern = (
        f" --grep='^Merge #{pr}\\b'"
        if group.upstream_repo == "bitcoin/bitcoin" else ""
    )
    return (
        f"M=$(git log --merges --first-parent --grep='{pattern}'"
        f"{extra_pattern} --format=%H {group.upstream_branch}); "
        f"git diff-tree -r -M --no-color --unified=3 -p $M^1 $M -- {path}"
    )


def _empty_counts() -> Dict[str, int]:
    return {"identical": 0, "different": 0, "upstream_only": 0,
            "dash_only": 0, "unmapped": 0}


class _DiffBuilder:
    def __init__(self, group: Group, norm: Normalizer, threshold: Fraction,
                 ids: IdAllocator):
        self.group = group
        self.norm = norm
        self.threshold = threshold
        self.ids = ids
        self.diffs: List[dict] = []

    def _alloc(self, role, upath, dpath, ublock, dblock) -> str:
        base = compute_base_id(
            SCHEMA_VERSION,
            (self.group.upstream_pr if self.group.upstream_pr is not None
             else self.group.upstream_sha),
            role,
            upath,
            dpath,
            raw_signature(ublock.removed_raw, ublock.added_raw) if ublock else "",
            raw_signature(dblock.removed_raw, dblock.added_raw) if dblock else "",
        )
        return self.ids.allocate(base)

    def add_paired(self, role, upath, dpath, ub: ChangeBlock, db: ChangeBlock,
                   score: Fraction, ordering: str, dash_sha: str):
        identical = _norm_sig(ub, "U", self.norm) == _norm_sig(db, "D", self.norm)
        cls = "identical" if identical else "different"
        d = {
            "id": self._alloc(role, upath, dpath, ub, db),
            "class": cls,
            "role": role,
            "upstream_path": upath,
            "dash_path": dpath,
            "ordering": ordering,
            "score": fraction_str(score),
            "upstream_hunk": hunk_dict(ub, "U", self.norm),
            "dash_hunk": hunk_dict(db, "D", self.norm),
            "provenance": {
                "upstream_command": _upstream_command(self.group, upath),
                "dash_command": _target_command(dash_sha, dpath),
            },
        }
        if identical:
            d["raw_equal"] = _raw_sig(ub) == _raw_sig(db)
        else:
            d["intraline"] = _intraline(ub, db)
        self.diffs.append(d)

    def add_upstream_only(self, role, upath, dpath, ub: ChangeBlock,
                          dash_sha: str):
        # dash_command is required by bd-manifest/1. Emit a genuine target-side
        # inspection command rooted at the primary target SHA.
        inspect_path = dpath or upath
        prov = {
            "upstream_command": _upstream_command(self.group, upath),
            "dash_command": _target_command(dash_sha, inspect_path),
        }
        self.diffs.append({
            "id": self._alloc(role, upath, dpath, ub, None),
            "class": "upstream-only",
            "role": role,
            "upstream_path": upath,
            "dash_path": dpath,
            "upstream_hunk": hunk_dict(ub, "U", self.norm),
            "provenance": prov,
        })

    def add_dash_only(self, role, upath, dpath, db: ChangeBlock, dash_sha: str):
        self.diffs.append({
            "id": self._alloc(role, upath, dpath, None, db),
            "class": "dash-only",
            "role": role,
            "upstream_path": upath,
            "dash_path": dpath,
            "dash_hunk": hunk_dict(db, "D", self.norm),
            "provenance": {"dash_command": _target_command(dash_sha, dpath)},
        })


def build_group_dict(
    extraction: GroupExtraction,
    norm: Normalizer,
    threshold: Fraction,
    ids: IdAllocator,
) -> dict:
    group, ufiles, dfiles, supplements = extraction

    commits = [
        {"sha": c.sha, "role": role, "subject": c.subject}
        for c, role in zip(group.commits, group.roles)
    ]

    if group.state == "unmapped":
        return {
            "key": group.key,
            "state": "unmapped",
            "commits": commits,
            "mapping_evidence": [
                {"source": e.source, "value": e.value, "outcome": e.outcome}
                for e in group.mapping_evidence
            ],
        }

    if group.state == "upstream-unresolved":
        upstream = {
            "merge_sha": None,
            "merge_parent1": None,
            "resolution_method": "unresolved",
            "resolution_command": group.resolution_command,
            "verified": False,
        }
        if group.upstream_candidates is not None:
            upstream["candidates"] = list(group.upstream_candidates)
        d = {
            "key": group.key,
            "state": "upstream-unresolved",
            "commits": commits,
            "upstream": upstream,
        }
        if group.upstream_pr is not None:
            d["upstream_pr"] = group.upstream_pr
        return d

    # -- ok group ------------------------------------------------------
    primary_sha = group.commits[0].sha
    builder = _DiffBuilder(group, norm, threshold, ids)
    file_records: List[dict] = []
    seen_files = set()

    def add_file_record(rec: dict):
        key = (rec.get("upstream_path"), rec.get("dash_path"), rec["state"])
        if key not in seen_files:
            seen_files.add(key)
            file_records.append(rec)

    u_ok = [f for f in ufiles if f.state == "ok"]
    d_ok = [f for f in dfiles if f.state == "ok"]

    # Skipped files (either side) recorded, no differences (E5).
    for fp in ufiles:
        if fp.state != "ok":
            add_file_record({
                "upstream_path": fp.path, "dash_path": None,
                "state": fp.state, "skip_reason": fp.skip_reason,
                "inspect_command": _upstream_command(group, fp.path or ""),
            })
    for fp in dfiles:
        if fp.state != "ok":
            add_file_record({
                "upstream_path": None, "dash_path": fp.path,
                "state": fp.state, "skip_reason": fp.skip_reason,
                "inspect_command": _target_command(primary_sha, fp.path or ""),
            })

    pairs, uu, du = pair_files(u_ok, d_ok, [])

    for ui, di in pairs:
        uf, df = u_ok[ui], d_ok[di]
        add_file_record({
            "upstream_path": uf.path, "dash_path": df.path, "state": "ok"
        })
        accepted, hu, hd = pair_hunks(uf.blocks, df.blocks, norm, threshold)
        ordering = _mark_crossed(accepted)
        for pos, (bi, bj, score) in enumerate(accepted):
            builder.add_paired(
                "primary", uf.path, df.path,
                uf.blocks[bi], df.blocks[bj], score, ordering[pos], primary_sha,
            )
        for bi in hu:
            builder.add_upstream_only("primary", uf.path, df.path,
                                      uf.blocks[bi], primary_sha)
        for bj in hd:
            builder.add_dash_only("primary", None, df.path,
                                  df.blocks[bj], primary_sha)

    for ui in uu:
        uf = u_ok[ui]
        add_file_record({"upstream_path": uf.path, "dash_path": None, "state": "ok"})
        for b in uf.blocks:
            builder.add_upstream_only("primary", uf.path, None, b, primary_sha)

    for di in du:
        df = d_ok[di]
        add_file_record({"upstream_path": None, "dash_path": df.path, "state": "ok"})
        for b in df.blocks:
            builder.add_dash_only("primary", None, df.path, b, primary_sha)

    # Supplements: sibling dash-only sections (D5).
    for sha, sfiles in supplements:
        for fp in sfiles:
            if fp.state != "ok":
                add_file_record({
                    "upstream_path": None, "dash_path": fp.path,
                    "state": fp.state, "skip_reason": fp.skip_reason,
                    "inspect_command": _target_command(sha, fp.path or ""),
                })
                continue
            add_file_record({"upstream_path": None, "dash_path": fp.path, "state": "ok"})
            for b in fp.blocks:
                builder.add_dash_only("supplement", None, fp.path, b, sha)

    counts = _empty_counts()
    for d in builder.diffs:
        counts[_CLASS_TO_COUNT_KEY[d["class"]]] += 1

    upstream = {
        "merge_sha": group.merge_sha,
        "merge_parent1": group.merge_parent1,
        "resolution_method": group.resolution_method,
        "resolution_command": group.resolution_command,
        "verified": group.upstream_verified,
    }
    out = {
        "key": group.key,
        "state": "ok",
        "upstream": upstream,
        "commits": commits,
        "files": file_records,
        "differences": builder.diffs,
        "counts": counts,
    }
    if group.upstream_pr is not None:
        out["upstream_pr"] = group.upstream_pr
    if group.upstream_title:
        out["upstream_title"] = group.upstream_title
    return out


def build_manifest(
    source: dict,
    generator: dict,
    matcher: dict,
    extractions: List[GroupExtraction],
    generated_at: str,
    run_state: str = "ok",
    run_error: Optional[Tuple[str, str]] = None,
    group_order: Optional[List[str]] = None,
) -> dict:
    """Assemble the full manifest dict (unserialized)."""
    ids = IdAllocator()
    threshold = _parse_fraction(matcher["score_threshold"])
    order = group_order or [g[0].key for g in extractions]

    group_dicts = []
    summary_counts = _empty_counts()
    groups_ok = groups_unmapped = groups_unresolved = 0

    for extraction in extractions:
        group = extraction[0]
        norm = Normalizer(matcher["token_map"], group.key, order)
        gd = build_group_dict(extraction, norm, threshold, ids)
        group_dicts.append(gd)
        if gd["state"] == "ok":
            groups_ok += 1
            for k, v in gd["counts"].items():
                summary_counts[k] += v
        elif gd["state"] == "unmapped":
            groups_unmapped += 1
        elif gd["state"] == "upstream-unresolved":
            groups_unresolved += 1

    run = {"state": run_state, "generated_at": generated_at}
    if run_error is not None:
        run["error_code"], run["error_detail"] = run_error

    manifest = {
        "schema_version": SCHEMA_VERSION,
        "run": run,
        "source": source,
        "generator": generator,
        "matcher": matcher,
        "groups": group_dicts,
        "summary": {
            "groups_total": len(group_dicts),
            "groups_ok": groups_ok,
            "groups_unmapped": groups_unmapped,
            "groups_upstream_unresolved": groups_unresolved,
            "counts": summary_counts,
        },
    }
    return manifest


def _parse_fraction(s: str) -> Fraction:
    num, den = s.split("/")
    return Fraction(int(num), int(den))
