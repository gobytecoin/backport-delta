"""Canonical manifest serialization + invariant checks (SCHEMA §1, M1-M7).

The canonical form is ``json.dumps(obj, sort_keys=True,
separators=(",", ":"), ensure_ascii=False)`` — byte-identical for identical
inputs (M6). Files are written as UTF-8 with no trailing newline so the
on-disk bytes equal the canonical string exactly.
"""

from __future__ import annotations

import json
from typing import List

_COUNT_KEYS = ("identical", "different", "upstream_only", "dash_only", "unmapped")

_CLASS_TO_COUNT_KEY = {
    "identical": "identical",
    "different": "different",
    "upstream-only": "upstream_only",
    "dash-only": "dash_only",
    "unmapped": "unmapped",
}


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def write_manifest(obj, path: str) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(canonical_json(obj))


def check_invariants(manifest: dict) -> List[str]:
    """Return a list of invariant-violation messages (empty => all pass)."""
    errors: List[str] = []
    seen_ids = set()
    summary_totals = {k: 0 for k in _COUNT_KEYS}

    for g in manifest.get("groups", []):
        key = g.get("key", "?")
        state = g.get("state")

        if state == "unmapped":
            # M4
            if not g.get("mapping_evidence"):
                errors.append(f"M4: unmapped group {key} has empty mapping_evidence")
            if "upstream" in g:
                errors.append(f"M4: unmapped group {key} carries an upstream object")
            if g.get("differences"):
                errors.append(f"M4: unmapped group {key} carries differences")
            continue

        if state == "upstream-unresolved":
            # M5
            up = g.get("upstream", {})
            if up.get("resolution_method") != "unresolved":
                errors.append(f"M5: {key} resolution_method != unresolved")
            if up.get("merge_sha") is not None:
                errors.append(f"M5: {key} merge_sha not null")
            if g.get("differences"):
                errors.append(f"M5: upstream-unresolved group {key} carries differences")
            continue

        # ok group -> M1/M2/M3/M7
        derived = {k: 0 for k in _COUNT_KEYS}
        for d in g.get("differences", []):
            did = d.get("id")
            if did in seen_ids:
                errors.append(f"M2: duplicate difference id {did}")
            seen_ids.add(did)

            cls = d.get("class")
            ckey = _CLASS_TO_COUNT_KEY.get(cls)
            if ckey:
                derived[ckey] += 1

            if d.get("role") == "supplement" and cls != "dash-only":
                errors.append(f"M3: supplement difference {did} has class {cls}")

            for hk in ("upstream_hunk", "dash_hunk"):
                h = d.get(hk)
                if not h:
                    continue
                if "removed_norm" in h and h["removed_norm"] == h.get("removed_raw"):
                    errors.append(f"M7: {did} {hk}.removed_norm equals removed_raw")
                if "added_norm" in h and h["added_norm"] == h.get("added_raw"):
                    errors.append(f"M7: {did} {hk}.added_norm equals added_raw")

        stored = g.get("counts", {})
        for k in _COUNT_KEYS:
            if stored.get(k, 0) != derived[k]:
                errors.append(
                    f"M1: group {key} counts.{k}={stored.get(k)} != derived {derived[k]}"
                )
            summary_totals[k] += derived[k]

    # M1 at summary level
    summ = manifest.get("summary", {}).get("counts", {})
    for k in _COUNT_KEYS:
        if summ.get(k, 0) != summary_totals[k]:
            errors.append(
                f"M1: summary.counts.{k}={summ.get(k)} != sum {summary_totals[k]}"
            )

    # M6: canonical round-trip is byte-stable
    if canonical_json(json.loads(canonical_json(manifest))) != canonical_json(manifest):
        errors.append("M6: manifest is not canonical-stable under round-trip")

    return errors
