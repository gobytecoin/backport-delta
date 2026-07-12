"""Deterministic diff-of-diffs matcher (DESIGN §5).

Given the upstream and Dash change blocks for a group, this module pairs
files and hunks, classifies each into the five deterministic classes
(identical / different / upstream-only / dash-only / unmapped), computes
intraline token opcodes for ``different`` pairs, and assigns stable IDs.

No floating point anywhere: pairing scores are exact rationals
(``fractions.Fraction``) and all tie-breaking is by document order (D3).
"""

from __future__ import annotations

import difflib
import re
from collections import Counter
from fractions import Fraction
from typing import Dict, List, Optional, Tuple

from .ids import IdAllocator, compute_base_id, raw_signature
from .model import ChangeBlock, FilePatch
from .normalize import Normalizer

# C++-aware token boundaries for intraline diffing (DESIGN §5.4).
_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|::|->|\S")


# ---------------------------------------------------------------------------
# Scoring (§5.4)
# ---------------------------------------------------------------------------

def _inter_union(a: List[str], b: List[str]) -> Tuple[int, int]:
    ca, cb = Counter(a), Counter(b)
    keys = set(ca) | set(cb)
    inter = sum(min(ca[k], cb[k]) for k in keys)
    union = sum(max(ca[k], cb[k]) for k in keys)
    return inter, union


def _multiset_jaccard(a: List[str], b: List[str]) -> Fraction:
    """Exact Jaccard over line multisets. Two empty multisets score 1."""
    inter, union = _inter_union(a, b)
    if union == 0:
        return Fraction(1, 1)
    return Fraction(inter, union)


def score_pair(u: ChangeBlock, d: ChangeBlock, norm: Normalizer) -> Fraction:
    """Content-weighted combined Jaccard over the removed and added dimensions.

    Implementation note: DESIGN §5.4 writes ``0.5*J(removed)+0.5*J(added)``,
    but that fixed split is internally inconsistent at the empty-dimension
    edge — a pure-addition hunk (removed empty on both sides) needs to reach
    score 1 when the additions match, which forces J(empty,empty)=1, but then
    two pure-addition hunks with *disjoint* additions score 0.5 and wrongly
    pair, defeating the §5.4 rationale that context-drift pairs must not pair.
    We instead weight each dimension by its union size:

        score = (inter_removed + inter_added) / (union_removed + union_added)

    This reduces to the design's 0.5/0.5 average when both dimensions have
    equal union size, keeps identical hunks at score 1, keeps disjoint hunks
    (pure-addition or context-drift) at score 0, and never divides by zero for
    a real change block. Scores remain exact rationals (no floats, D3).
    """
    ur = norm.norm_lines(u.removed_raw, "U")
    ua = norm.norm_lines(u.added_raw, "U")
    dr = norm.norm_lines(d.removed_raw, "D")
    da = norm.norm_lines(d.added_raw, "D")
    ir, unr = _inter_union(ur, dr)
    ia, una = _inter_union(ua, da)
    denom = unr + una
    if denom == 0:
        return Fraction(0, 1)
    return Fraction(ir + ia, denom)


def fraction_str(fr: Fraction) -> str:
    return f"{fr.numerator}/{fr.denominator}"


# ---------------------------------------------------------------------------
# Classification helpers
# ---------------------------------------------------------------------------

def _norm_sig(block: ChangeBlock, side: str, norm: Normalizer) -> Tuple[tuple, tuple]:
    return (
        tuple(norm.norm_lines(block.removed_raw, side)),
        tuple(norm.norm_lines(block.added_raw, side)),
    )


def _raw_sig(block: ChangeBlock) -> Tuple[tuple, tuple]:
    return (tuple(block.removed_raw), tuple(block.added_raw))


def _tokens(block: ChangeBlock) -> List[str]:
    text = "\n".join(block.removed_raw + block.added_raw)
    return _TOKEN_RE.findall(text)


def _intraline(u: ChangeBlock, d: ChangeBlock) -> List[dict]:
    ut, dt = _tokens(u), _tokens(d)
    sm = difflib.SequenceMatcher(a=ut, b=dt, autojunk=False)
    ops = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        ops.append({"op": op, "u": [i1, i2], "d": [j1, j2]})
    return ops


# ---------------------------------------------------------------------------
# Hunk serialization to manifest form
# ---------------------------------------------------------------------------

def hunk_dict(block: ChangeBlock, side: str, norm: Normalizer) -> dict:
    """Serialize a change block to the manifest ``hunk`` shape. ``_norm``
    arrays are omitted when byte-equal to ``_raw`` (M7 canonical-form rule)."""
    h = {
        "header": block.header,
        "removed_raw": list(block.removed_raw),
        "added_raw": list(block.added_raw),
    }
    rn = norm.norm_lines(block.removed_raw, side)
    an = norm.norm_lines(block.added_raw, side)
    if rn != list(block.removed_raw):
        h["removed_norm"] = rn
    if an != list(block.added_raw):
        h["added_norm"] = an
    if block.context_before:
        h["context_before"] = list(block.context_before)
    if block.context_after:
        h["context_after"] = list(block.context_after)
    return h


# ---------------------------------------------------------------------------
# Hunk pairing within a paired file (§5.4)
# ---------------------------------------------------------------------------

def pair_hunks(
    us: List[ChangeBlock],
    ds: List[ChangeBlock],
    norm: Normalizer,
    threshold: Fraction,
) -> Tuple[List[Tuple[int, int, Fraction]], List[int], List[int]]:
    """Return (accepted_pairs, unpaired_u_idx, unpaired_d_idx).

    Stable greedy assignment: candidate pairs sorted by (-score, u.idx, d.idx)
    with exact-rational scores; greedily accept when both endpoints are free.
    """
    candidates: List[Tuple[Fraction, int, int]] = []
    for ui, u in enumerate(us):
        for di, d in enumerate(ds):
            s = score_pair(u, d, norm)
            if s >= threshold:
                candidates.append((s, ui, di))

    # Sort: descending score, then ascending u index, then ascending d index.
    candidates.sort(key=lambda c: (-c[0], c[1], c[2]))

    u_taken = [False] * len(us)
    d_taken = [False] * len(ds)
    accepted: List[Tuple[int, int, Fraction]] = []
    for s, ui, di in candidates:
        if not u_taken[ui] and not d_taken[di]:
            u_taken[ui] = True
            d_taken[di] = True
            accepted.append((ui, di, s))

    accepted.sort(key=lambda p: (p[0], p[1]))
    unpaired_u = [i for i in range(len(us)) if not u_taken[i]]
    unpaired_d = [i for i in range(len(ds)) if not d_taken[i]]
    return accepted, unpaired_u, unpaired_d


def _mark_crossed(accepted: List[Tuple[int, int, Fraction]]) -> Dict[int, str]:
    """Map accepted-pair position -> 'in-order'|'crossed'. A pair is crossed if
    it is inverted in d-order relative to any other accepted pair (§5.4)."""
    ordering: Dict[int, str] = {}
    for a in range(len(accepted)):
        ua, da, _ = accepted[a]
        crossed = False
        for b in range(len(accepted)):
            if a == b:
                continue
            ub, db, _ = accepted[b]
            if (ua - ub) * (da - db) < 0:
                crossed = True
                break
        ordering[a] = "crossed" if crossed else "in-order"
    return ordering


# ---------------------------------------------------------------------------
# File pairing (§5.3)
# ---------------------------------------------------------------------------

def _path_map_apply(path: Optional[str], path_map: List[dict]) -> Optional[str]:
    for entry in path_map:
        if entry["upstream"] == path:
            return entry["dash"]
    return path


def pair_files(
    us: List[FilePatch],
    ds: List[FilePatch],
    path_map: List[dict],
) -> Tuple[List[Tuple[int, int]], List[int], List[int]]:
    """Deterministic file pairing: exact path, then path-map, then rename
    endpoint overlap. Returns (pairs, unpaired_u_idx, unpaired_d_idx)."""
    d_taken = [False] * len(ds)
    pairs: List[Tuple[int, int]] = []

    order = sorted(range(len(us)), key=lambda i: (us[i].path or "", us[i].old_path or ""))
    for ui in order:
        u = us[ui]
        u_new_mapped = _path_map_apply(u.new_path, path_map)
        best = None
        for di in range(len(ds)):
            if d_taken[di]:
                continue
            d = ds[di]
            match = (
                (u.new_path is not None and u.new_path == d.new_path)
                or (u_new_mapped is not None and u_new_mapped == d.new_path)
                or (u.old_path is not None and u.old_path == d.old_path)
                or (u.new_path is not None and u.new_path == d.old_path)
                or (u.old_path is not None and u.old_path == d.new_path)
            )
            if match:
                # Prefer the lexicographically smallest dash path for stability.
                if best is None or (d.path or "") < (ds[best].path or ""):
                    best = di
        if best is not None:
            d_taken[best] = True
            pairs.append((ui, best))

    paired_u = {p[0] for p in pairs}
    unpaired_u = [i for i in range(len(us)) if i not in paired_u]
    unpaired_d = [i for i in range(len(ds)) if not d_taken[i]]
    return pairs, unpaired_u, unpaired_d
