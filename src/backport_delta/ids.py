"""Stable difference IDs (DESIGN §5.5).

An ID is content-derived (from *raw* signatures, so it survives token-map
version bumps), position-independent (no line numbers, so it survives context
drift in other hunks), and collision-scoped by PR group / role / file pair.
Two textually identical differences in the same file+group are the same
difference repeated and are disambiguated by an appended ``#2``/``#3`` ordinal.
"""

from __future__ import annotations

import hashlib
from typing import Dict, List, Optional, Union


def raw_signature(removed: Optional[List[str]], added: Optional[List[str]]) -> str:
    """Deterministic serialization of a hunk's raw change signature.

    ``None`` (absent hunk) yields the empty string, per DESIGN §5.5's
    ``raw_signature(U hunk or "")``.
    """
    if removed is None and added is None:
        return ""
    r = "\n".join(removed or [])
    a = "\n".join(added or [])
    return "R\n" + r + "\nA\n" + a


def file_pair_key(upstream_path: Optional[str], dash_path: Optional[str]) -> str:
    u = upstream_path if upstream_path else "-"
    d = dash_path if dash_path else "-"
    return f"U:{u}\0D:{d}"


def compute_base_id(
    schema_version: str,
    upstream_pr: Optional[Union[int, str]],
    role: str,
    upstream_path: Optional[str],
    dash_path: Optional[str],
    raw_sig_u: str,
    raw_sig_d: str,
) -> str:
    parts = [
        schema_version,
        str(upstream_pr) if upstream_pr is not None else "none",
        role,
        file_pair_key(upstream_path, dash_path),
        raw_sig_u,
        raw_sig_d,
    ]
    h = hashlib.sha256()
    h.update("\0".join(parts).encode("utf-8"))
    return "bd1:" + h.hexdigest()[:16]


class IdAllocator:
    """Allocates unique difference IDs, appending occurrence ordinals for
    genuine repeats (M2)."""

    def __init__(self):
        self._counts: Dict[str, int] = {}

    def allocate(self, base_id: str) -> str:
        n = self._counts.get(base_id, 0) + 1
        self._counts[base_id] = n
        if n == 1:
            return base_id
        return f"{base_id}#{n}"
