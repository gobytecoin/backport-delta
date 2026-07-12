"""Hand-rolled structural validators (DESIGN §7/D10, SCHEMA §2).

No ``jsonschema`` dependency (stdlib-only). Two entry points:

* :func:`validate_manifest` — light structural check of ``bd-manifest/1`` plus
  the M1-M7 invariants (delegated to :mod:`manifest`).
* :func:`validate_annotations` — full ``bd-annotations/1`` structural check
  plus the A1-A6 invariants. Any single violation rejects the whole file
  (E6) — annotations are validated wholesale, never partially accepted, and
  size caps are hard rejects, never truncations (A6).

The annotation schema has **no field that can carry evidence** (A4); this is
enforced structurally by rejecting unknown keys at every level, so an
annotation file cannot smuggle a hunk, count, class, or path pairing.
"""

from __future__ import annotations

import re
from typing import List, Tuple

from . import ANNOTATIONS_SCHEMA_VERSION, SCHEMA_VERSION
from .manifest import check_invariants

_SHA40 = re.compile(r"^[0-9a-f]{40}$")
_DIFF_ID = re.compile(r"^bd1:[0-9a-f]{16}(#[0-9]+)?$")

_JUDGMENTS = {"adaptation", "workaround", "missing-prereq",
              "regression-risk", "question", "note"}
_CONFIDENCE = {"high", "medium", "low"}
_SEVERITY = {"high", "medium", "low"}
_PRODUCER_KINDS = {"agent", "policy", "human"}


class _Rejector:
    def __init__(self):
        self.errors: List[str] = []

    def bad(self, msg: str):
        self.errors.append(msg)

    def require_keys(self, obj, required, allowed, where):
        if not isinstance(obj, dict):
            self.bad(f"{where}: expected object")
            return False
        for k in required:
            if k not in obj:
                self.bad(f"{where}: missing required key '{k}'")
        for k in obj:
            if k not in allowed:
                self.bad(f"{where}: unknown key '{k}' (additionalProperties:false)")
        return True

    def enum(self, val, options, where):
        if val not in options:
            self.bad(f"{where}: value {val!r} not in {sorted(options)}")

    def string_max(self, val, maxlen, where):
        if not isinstance(val, str):
            self.bad(f"{where}: expected string")
        elif len(val) > maxlen:
            self.bad(f"{where}: length {len(val)} exceeds maxLength {maxlen}")


# ---------------------------------------------------------------------------
# Annotations (bd-annotations/1)
# ---------------------------------------------------------------------------

_ANNOT_TOP = {"schema_version", "producer", "manifest_head_sha",
              "carried_from", "annotations", "group_summaries"}
_ANNOT_TOP_REQ = {"schema_version", "producer", "manifest_head_sha", "annotations"}
_ANNOT_ITEM = {"difference_id", "judgment", "confidence", "severity",
               "rationale_md", "refs", "suggested_upstream_prs"}
_ANNOT_ITEM_REQ = {"difference_id", "judgment", "confidence", "rationale_md"}
_PRODUCER_KEYS = {"name", "kind", "session"}
_GROUP_SUMMARY_KEYS = {"group_key", "summary_md", "suggested_upstream_prs"}


def validate_annotations(annot: dict, manifest: dict) -> Tuple[bool, List[str]]:
    r = _Rejector()

    if not r.require_keys(annot, _ANNOT_TOP_REQ, _ANNOT_TOP, "annotations"):
        return False, r.errors

    if annot.get("schema_version") != ANNOTATIONS_SCHEMA_VERSION:
        r.bad(f"schema_version must be {ANNOTATIONS_SCHEMA_VERSION!r}")

    prod = annot.get("producer")
    if r.require_keys(prod, {"name", "kind"}, _PRODUCER_KEYS, "producer"):
        r.string_max(prod.get("name", ""), 128, "producer.name")
        r.enum(prod.get("kind"), _PRODUCER_KINDS, "producer.kind")
        if "session" in prod:
            r.string_max(prod["session"], 128, "producer.session")

    head = annot.get("manifest_head_sha", "")
    if not isinstance(head, str) or not _SHA40.match(head):
        r.bad("manifest_head_sha must be 40-hex")
    if "carried_from" in annot:
        if not _SHA40.match(str(annot["carried_from"])):
            r.bad("carried_from must be 40-hex")

    # Collect manifest evidence keys for A1-A3.
    manifest_head = manifest.get("source", {}).get("head_sha")
    all_ids = set()
    all_group_keys = set()
    for g in manifest.get("groups", []):
        all_group_keys.add(g.get("key"))
        for d in g.get("differences", []):
            all_ids.add(d.get("id"))

    # A1
    if head != manifest_head:
        r.bad(f"A1: manifest_head_sha {head} != manifest source.head_sha {manifest_head}")

    items = annot.get("annotations")
    if not isinstance(items, list):
        r.bad("annotations: expected array")
        items = []
    for i, item in enumerate(items):
        where = f"annotations[{i}]"
        if not r.require_keys(item, _ANNOT_ITEM_REQ, _ANNOT_ITEM, where):
            continue
        did = item.get("difference_id", "")
        if not isinstance(did, str) or not _DIFF_ID.match(did):
            r.bad(f"{where}.difference_id malformed: {did!r}")
        elif did not in all_ids:  # A2
            r.bad(f"A2: {where}.difference_id {did} not present in manifest")
        r.enum(item.get("judgment"), _JUDGMENTS, f"{where}.judgment")
        r.enum(item.get("confidence"), _CONFIDENCE, f"{where}.confidence")
        if "severity" in item:
            r.enum(item["severity"], _SEVERITY, f"{where}.severity")
        r.string_max(item.get("rationale_md", ""), 4000, f"{where}.rationale_md")
        _check_refs(r, item.get("refs"), f"{where}.refs")
        _check_prs(r, item.get("suggested_upstream_prs"),
                   f"{where}.suggested_upstream_prs")

    for i, gs in enumerate(annot.get("group_summaries", []) or []):
        where = f"group_summaries[{i}]"
        if not r.require_keys(gs, {"group_key", "summary_md"},
                              _GROUP_SUMMARY_KEYS, where):
            continue
        gk = gs.get("group_key")
        if gk not in all_group_keys:  # A3
            r.bad(f"A3: {where}.group_key {gk!r} not present in manifest")
        r.string_max(gs.get("summary_md", ""), 4000, f"{where}.summary_md")
        _check_prs(r, gs.get("suggested_upstream_prs"),
                   f"{where}.suggested_upstream_prs")

    return (len(r.errors) == 0), r.errors


def _check_refs(r: _Rejector, refs, where):
    if refs is None:
        return
    if not isinstance(refs, list):
        r.bad(f"{where}: expected array")
        return
    if len(refs) > 16:  # A6
        r.bad(f"A6: {where} has {len(refs)} items, maxItems 16")
    for j, ref in enumerate(refs):
        r.string_max(ref, 256, f"{where}[{j}]")


def _check_prs(r: _Rejector, prs, where):
    if prs is None:
        return
    if not isinstance(prs, list):
        r.bad(f"{where}: expected array")
        return
    if len(prs) > 8:  # A6
        r.bad(f"A6: {where} has {len(prs)} items, maxItems 8")
    for j, pr in enumerate(prs):
        if not isinstance(pr, int) or isinstance(pr, bool) or pr < 1:
            r.bad(f"{where}[{j}]: expected integer >= 1")


# ---------------------------------------------------------------------------
# Manifest (bd-manifest/1) — light structural + invariants
# ---------------------------------------------------------------------------

_MANIFEST_TOP_REQ = {"schema_version", "run", "source", "generator",
                     "matcher", "groups", "summary"}
_DIFF_CLASSES = {"identical", "different", "upstream-only", "dash-only", "unmapped"}


def validate_manifest(manifest: dict) -> Tuple[bool, List[str]]:
    r = _Rejector()
    if not isinstance(manifest, dict):
        return False, ["manifest: expected object"]
    for k in _MANIFEST_TOP_REQ:
        if k not in manifest:
            r.bad(f"manifest: missing required key '{k}'")
    if manifest.get("schema_version") != SCHEMA_VERSION:
        r.bad(f"schema_version must be {SCHEMA_VERSION!r}")

    src = manifest.get("source", {})
    head = src.get("head_sha", "")
    if not _SHA40.match(str(head)):
        r.bad("source.head_sha must be 40-hex")

    for g in manifest.get("groups", []):
        for d in g.get("differences", []):
            did = d.get("id", "")
            if not _DIFF_ID.match(str(did)):
                r.bad(f"difference id malformed: {did!r}")
            cls = d.get("class")
            if cls not in _DIFF_CLASSES:
                r.bad(f"{did}: bad class {cls!r}")
            # allOf conditionals from SCHEMA §1
            if cls == "identical":
                if "raw_equal" not in d:
                    r.bad(f"{did}: identical requires raw_equal")
                if "upstream_hunk" not in d or "dash_hunk" not in d:
                    r.bad(f"{did}: identical requires both hunks")
            elif cls == "different":
                if "upstream_hunk" not in d or "dash_hunk" not in d:
                    r.bad(f"{did}: different requires both hunks")
            elif cls == "upstream-only":
                if "upstream_hunk" not in d or "dash_hunk" in d:
                    r.bad(f"{did}: upstream-only requires upstream_hunk and no dash_hunk")
            elif cls == "dash-only":
                if "dash_hunk" not in d or "upstream_hunk" in d:
                    r.bad(f"{did}: dash-only requires dash_hunk and no upstream_hunk")

    r.errors.extend(check_invariants(manifest))
    return (len(r.errors) == 0), r.errors
