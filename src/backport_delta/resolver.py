"""Commit -> upstream-PR mapping resolver (DESIGN §4).

Precedence (hard-ordered, first hit wins, later evidence never overrides):

1. Explicit trailer ``Backport-Of:`` / ``Backported-From:`` — value is
   ``bitcoin/bitcoin#NNNNN`` or a 40-hex upstream SHA. Multiple trailers on one
   commit is ambiguous -> unmapped.
2. Subject parse (covers the historical corpus).
3. Body parse (last resort): a single unambiguous ``bitcoin/bitcoin#NNNNN``
   with a backport/Merge subject.
4. Otherwise unmapped, recording every candidate considered.

Ambiguity is *always* unmapped, never best-guessed (D8): a wrong mapping is
worse than a missing one in a review tool.

Implementation note: the resolver is pure (no git) so it is exhaustively
testable. Trailers are parsed with a regex over the trailer block rather than
``git interpret-trailers`` — equivalent for the two accepted keys and keeps
this layer dependency-free. The subject patterns are ordered so a
``backport: Merge bitcoin#N`` primary is recognised before the generic
``backport: ...`` supplement pattern (see ``_SUBJECT_PATTERNS``).
"""

from __future__ import annotations

import re
from typing import List, Optional, Tuple

from .model import Commit, Group, MappingEvidenceItem

# Subject patterns, in priority order. Each yields (role, pr_number).
_SUBJECT_PATTERNS = [
    (re.compile(r"^Merge bitcoin/bitcoin#(\d+)\b"), "primary"),
    (re.compile(r"^Merge #(\d+):"), "primary"),  # bitcoin-era
    (re.compile(r"^(?:partial )?backport:?\s+Merge bitcoin(?:/bitcoin)?#(\d+)\b"), "primary"),
    (re.compile(r"^backport:?\s+.*bitcoin#(\d+)\b"), "supplement"),
]

_TRAILER_RE = re.compile(
    r"^(Backport-Of|Backported-From):\s*(.+?)\s*$", re.MULTILINE
)
_TRAILER_VALUE_PR = re.compile(r"^bitcoin/bitcoin#(\d+)$")
_TRAILER_VALUE_SHA = re.compile(r"^[0-9a-f]{40}$")

# Any upstream PR reference anywhere (used for ambiguity detection).
_ANY_UPSTREAM_REF = re.compile(r"bitcoin(?:/bitcoin)?#(\d+)")
# The "Merge bitcoin#X, Y, Z" multi-PR list form.
_MULTI_PR_LIST = re.compile(r"bitcoin(?:/bitcoin)?#(\d+)((?:\s*,\s*#?\d+)+)")


def _distinct_upstream_prs(text: str) -> List[str]:
    """Ordered, de-duplicated upstream PR numbers referenced in ``text``,
    including comma-list continuations (``bitcoin#X, Y``)."""
    found: List[str] = []

    def _add(n: str):
        if n not in found:
            found.append(n)

    for m in _MULTI_PR_LIST.finditer(text):
        _add(m.group(1))
        for extra in re.findall(r"#?(\d+)", m.group(2)):
            _add(extra)
    for m in _ANY_UPSTREAM_REF.finditer(text):
        _add(m.group(1))
    return found


class _Resolution:
    __slots__ = ("pr", "role", "evidence")

    def __init__(self, pr: Optional[int], role: Optional[str],
                 evidence: List[MappingEvidenceItem]):
        self.pr = pr
        self.role = role  # primary | supplement | None(=unmapped)
        self.evidence = evidence


def _resolve_commit(commit: Commit) -> _Resolution:
    ev: List[MappingEvidenceItem] = []
    message = commit.message or commit.subject
    subject = commit.subject

    # 1. Trailers -------------------------------------------------------
    trailers = _TRAILER_RE.findall(message)
    if trailers:
        if len(trailers) > 1:
            for k, v in trailers:
                ev.append(MappingEvidenceItem("trailer", f"{k}: {v}",
                                              "rejected: multiple backport trailers (ambiguous)"))
            return _Resolution(None, None, ev)
        key, value = trailers[0]
        m = _TRAILER_VALUE_PR.match(value)
        if m:
            ev.append(MappingEvidenceItem("trailer", f"{key}: {value}",
                                          f"accepted: bitcoin#{m.group(1)}"))
            return _Resolution(int(m.group(1)), "primary", ev)
        if _TRAILER_VALUE_SHA.match(value):
            # A direct upstream SHA trailer; upstream resolution uses the SHA
            # (trailer-sha method). We still need a PR key for grouping, so a
            # bare-SHA trailer without a PR is recorded but treated as unmapped
            # for the PR-keyed grouping in stage 1 (documented limitation).
            ev.append(MappingEvidenceItem("trailer", f"{key}: {value}",
                                          "rejected: bare upstream SHA trailer not PR-keyed (stage-1 limitation)"))
            return _Resolution(None, None, ev)
        ev.append(MappingEvidenceItem("trailer", f"{key}: {value}",
                                      "rejected: unrecognized trailer value form"))
        return _Resolution(None, None, ev)

    # 2. Subject --------------------------------------------------------
    subj_prs = _distinct_upstream_prs(subject)
    if len(subj_prs) > 1:
        ev.append(MappingEvidenceItem("subject", subject,
                                      f"rejected: multiple upstream PRs referenced ({', '.join(subj_prs)})"))
        return _Resolution(None, None, ev)

    for pat, role in _SUBJECT_PATTERNS:
        m = pat.match(subject)
        if m:
            pr = int(m.group(1))
            ev.append(MappingEvidenceItem("subject", subject,
                                          f"accepted: bitcoin#{pr} (role={role})"))
            return _Resolution(pr, role, ev)

    # 3. Body -----------------------------------------------------------
    if re.match(r"^(backport|Merge)\b", subject, re.IGNORECASE):
        body = "\n".join(message.splitlines()[1:])
        body_prs = _distinct_upstream_prs(body)
        if len(body_prs) == 1:
            pr = int(body_prs[0])
            ev.append(MappingEvidenceItem("body", body.strip()[:200],
                                          f"accepted: bitcoin#{pr} (single body reference)"))
            return _Resolution(pr, "primary", ev)
        if len(body_prs) > 1:
            ev.append(MappingEvidenceItem("body", body.strip()[:200],
                                          f"rejected: multiple upstream PRs in body ({', '.join(body_prs)})"))
            return _Resolution(None, None, ev)

    # 4. Unmapped -------------------------------------------------------
    ev.append(MappingEvidenceItem("subject", subject,
                                  "rejected: no trailer, subject, or body evidence matched"))
    return _Resolution(None, None, ev)


def _resolution_command(pr: int) -> str:
    return (
        "git log --merges --first-parent "
        f"--grep='^Merge bitcoin/bitcoin#{pr}\\b' "
        f"--grep='^Merge #{pr}\\b' --format=%H master"
    )


def resolve_groups(commits: List[Commit]) -> List[Group]:
    """Map an ordered commit list into ordered mapping groups (DESIGN §4)."""
    groups: List[Group] = []
    primary_by_pr = {}  # pr -> Group

    for commit in commits:
        res = _resolve_commit(commit)

        if res.role == "primary":
            if res.pr in primary_by_pr:
                # Two primaries for the same upstream PR -> ambiguous (unmapped).
                ev = list(res.evidence)
                ev.append(MappingEvidenceItem(
                    "subject", commit.subject,
                    f"rejected: duplicate primary for bitcoin#{res.pr} "
                    f"(already claimed by {primary_by_pr[res.pr].commits[0].sha})"))
                groups.append(_unmapped_group(commit, ev))
                continue
            g = Group(
                key=f"bitcoin#{res.pr}",
                state="ok",
                commits=[commit],
                roles=["primary"],
                upstream_pr=res.pr,
                resolution_method="merge-log-grep",
                resolution_command=_resolution_command(res.pr),
                upstream_verified=False,
            )
            groups.append(g)
            primary_by_pr[res.pr] = g

        elif res.role == "supplement":
            target = primary_by_pr.get(res.pr)
            if target is None:
                ev = list(res.evidence)
                ev.append(MappingEvidenceItem(
                    "subject", commit.subject,
                    f"rejected: supplement names bitcoin#{res.pr} which has no "
                    f"preceding primary in the branch"))
                groups.append(_unmapped_group(commit, ev))
            else:
                target.commits.append(commit)
                target.roles.append("supplement")

        else:
            groups.append(_unmapped_group(commit, res.evidence))

    return groups


def _unmapped_group(commit: Commit, evidence: List[MappingEvidenceItem]) -> Group:
    return Group(
        key=f"unmapped:{commit.sha[:12]}",
        state="unmapped",
        commits=[commit],
        roles=["unmapped"],
        mapping_evidence=evidence,
    )


def resolve_upstream(group: Group, bitcoin_repo, branch: str = "master") -> None:
    """Resolve a mapped group's upstream merge commit against a bitcoin mirror.

    If ``bitcoin_repo`` is None the group stays 'ok' but *unverified*
    (``merge_sha: null``, ``verified: false``) with the exact
    ``resolution_command`` recorded — the fixture/offline representation.

    With a mirror: exactly one merge match -> verified. Zero or >1 -> E1
    ``upstream-unresolved`` (never guessed).
    """
    if group.state != "ok" or group.upstream_pr is None:
        return
    if bitcoin_repo is None:
        group.upstream_verified = False
        group.merge_sha = None
        group.merge_parent1 = None
        return
    candidates = bitcoin_repo.find_merge_commits(group.upstream_pr, branch)
    if len(candidates) == 1:
        merge = candidates[0]
        group.merge_sha = merge
        group.merge_parent1 = bitcoin_repo.parent(merge, 1)
        group.upstream_verified = True
        group.upstream_title = _strip_merge_prefix(
            bitcoin_repo.commit_subject(merge), group.upstream_pr
        )
    else:
        group.state = "upstream-unresolved"
        group.resolution_method = "unresolved"
        group.merge_sha = None
        group.merge_parent1 = None
        group.upstream_verified = False
        group.upstream_candidates = candidates


def _strip_merge_prefix(subject: str, pr: int) -> str:
    for prefix in (f"Merge bitcoin/bitcoin#{pr}: ", f"Merge #{pr}: "):
        if subject.startswith(prefix):
            return subject[len(prefix):]
    return subject
