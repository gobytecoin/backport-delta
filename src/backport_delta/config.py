"""Default matcher configuration (versioned; embedded in every manifest).

The token/path maps are *data, not code* (DESIGN §5.2): changing them changes
manifest hashes and therefore produces a new report. Versions are recorded in
the manifest so any result is reproducible and auditable.
"""

from __future__ import annotations

import copy

DEFAULT_MATCHER = {
    "params_version": "bd-matcher/1",
    "score_threshold": "3/10",
    "token_map_version": "bd-tokenmap/1",
    "token_map": [
        {"from": "bitcoind", "to": "dashd"},
        {"from": "BITCOIND", "to": "DASHD"},
        {"from": "Bitcoin Core", "to": "Dash Core"},
    ],
    "path_map_version": "bd-pathmap/1",
    "path_map": [],
}


def default_matcher(upstream_repo: str = "bitcoin/bitcoin",
                    target_repo: str = "dashpay/dash") -> dict:
    matcher = copy.deepcopy(DEFAULT_MATCHER)
    if upstream_repo == "dashpay/dash" and target_repo == "gobytecoin/gobyte":
        matcher["token_map_version"] = "bd-tokenmap/gobyte-1"
        matcher["token_map"] = [
            {"from": "dashd", "to": "gobyted"},
            {"from": "Dash Core", "to": "GoByte Core"},
        ]
    return matcher
