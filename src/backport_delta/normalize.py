"""Normalization profiles for the matcher (DESIGN §5.2).

Two profiles exist:

* ``raw``   — the bytes of a line, verbatim. No token map, no whitespace
  folding. Used for stable IDs and the UI raw toggle.
* ``normalized`` — trailing whitespace stripped; internal runs of spaces/tabs
  collapsed to a single space *outside string literals*; then the ordered
  token map applied to the **upstream** side only.

The string-literal heuristic is intentionally lexer-free and cheap: split the
line on ``"``; even-indexed segments are "outside a string" and get whitespace
folded, odd-indexed segments are verbatim. This is documented as a heuristic
(DESIGN §5.2) and is fully deterministic.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional

_WS_RUN = re.compile(r"[ \t]+")


def collapse_ws_outside_strings(line: str) -> str:
    parts = line.split('"')
    for i in range(0, len(parts), 2):
        parts[i] = _WS_RUN.sub(" ", parts[i])
    return '"'.join(parts)


class Normalizer:
    """Per-group normalizer. Token-map entries gated by ``applies_from_group``
    are activated only for groups at or after the named group in branch order.
    """

    def __init__(
        self,
        token_map: List[Dict[str, str]],
        active_group_key: Optional[str],
        group_order: List[str],
    ):
        self._subs: List[tuple] = []
        for entry in token_map:
            guard = entry.get("applies_from_group")
            if guard is None:
                active = True
            elif guard in group_order and active_group_key in group_order:
                active = group_order.index(active_group_key) >= group_order.index(
                    guard
                )
            else:
                # Guard references a group not present in this run: cannot be
                # satisfied, so the substitution stays inactive (conservative).
                active = False
            if active:
                self._subs.append((entry["from"], entry["to"]))

    def norm_line(self, line: str, side: str) -> str:
        s = line.rstrip()
        s = collapse_ws_outside_strings(s)
        if side == "U":
            for frm, to in self._subs:
                s = s.replace(frm, to)
        return s

    def norm_lines(self, lines: List[str], side: str) -> List[str]:
        return [self.norm_line(ln, side) for ln in lines]
