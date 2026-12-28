"""Commit -> upstream-PR mapping resolver (DESIGN §4).

Precedence (hard-ordered, first hit wins, later evidence never overrides):

1. Explicit trailer ``Backport-Of:`` / ``Backported-From:`` — value is an
   upstream PR reference or, for Dash histories, a commit SHA. Multiple
   trailers on one commit is ambiguous -> unmapped.
2. Subject parse (covers historical Bitcoin and GoByte backport subjects).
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

from .gitutil import GitError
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
_DASH_UPSTREAM_REF = re.compile(r"(?:dashpay/dash#|Dash\s+#)(\d+)", re.IGNORECASE)
_DASH_MULTI_PR_LIST = re.compile(
    r"(?:dashpay/dash#|Dash\s+#)(\d+)((?:\s*,\s*#?\d+)+)", re.IGNORECASE
)
_DASH_UPSTREAM_SHA = re.compile(
    r"(?:dashpay/dash@|Dash\s+)([0-9a-f]{7,40})\b", re.IGNORECASE
)


def _distinct_upstream_prs(text: str, upstream_repo: str = "bitcoin/bitcoin") -> List[str]:
    """Ordered, de-duplicated upstream PR numbers referenced in ``text``,
    including comma-list continuations (``bitcoin#X, Y`` or ``Dash #X, Y``)."""
    found: List[str] = []

    def _add(n: str):
        if n not in found:
            found.append(n)

    refs, multi = (
        (_DASH_UPSTREAM_REF, _DASH_MULTI_PR_LIST)
        if upstream_repo == "dashpay/dash"
        else (_ANY_UPSTREAM_REF, _MULTI_PR_LIST)
    )
    for m in multi.finditer(text):
        _add(m.group(1))
        for extra in re.findall(r"#?(\d+)", m.group(2)):
            _add(extra)
    for m in refs.finditer(text):
        _add(m.group(1))
    return found


class _Resolution:
    __slots__ = ("pr", "role", "evidence", "upstream_sha", "sha_method")

    def __init__(self, pr: Optional[int], role: Optional[str],
                 evidence: List[MappingEvidenceItem],
                 upstream_sha: Optional[str] = None,
                 sha_method: Optional[str] = None):
        self.pr = pr
        self.role = role  # primary | supplement | None(=unmapped)
        self.evidence = evidence
        self.upstream_sha = upstream_sha
        self.sha_method = sha_method


def _resolve_commit(commit: Commit, upstream_repo: str) -> _Resolution:
    ev: List[MappingEvidenceItem] = []
    message = commit.message or commit.subject
    subject = commit.subject
    is_dash = upstream_repo == "dashpay/dash"
    upstream_name = "Dash" if is_dash else "bitcoin"

    # 1. Trailers -------------------------------------------------------
    trailers = _TRAILER_RE.findall(message)
    if trailers:
        if len(trailers) > 1:
            for k, v in trailers:
                ev.append(MappingEvidenceItem("trailer", f"{k}: {v}",
                                              "rejected: multiple backport trailers (ambiguous)"))
            return _Resolution(None, None, ev)
        key, value = trailers[0]
        if is_dash:
            sha_match = _DASH_UPSTREAM_SHA.fullmatch(value)
            if sha_match or _TRAILER_VALUE_SHA.fullmatch(value):
                sha = (sha_match.group(1) if sha_match else value).lower()
                ev.append(MappingEvidenceItem("trailer", f"{key}: {value}",
                                              f"accepted: Dash commit {sha}"))
                return _Resolution(None, "primary", ev, upstream_sha=sha,
                                   sha_method="trailer-sha")
        trailer_pattern = (
            re.compile(r"^(?:dashpay/dash#|Dash\s+#)(\d+)$", re.IGNORECASE)
            if is_dash else _TRAILER_VALUE_PR
        )
        m = trailer_pattern.match(value)
        if m:
            ev.append(MappingEvidenceItem("trailer", f"{key}: {value}",
                                          f"accepted: {upstream_name}#{m.group(1)}"))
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
    subj_prs = _distinct_upstream_prs(subject, upstream_repo)
    subj_shas = _DASH_UPSTREAM_SHA.findall(subject) if is_dash else []
    if subj_shas and not subj_prs and len(subj_shas) == 1:
        sha = subj_shas[0].lower()
        ev.append(MappingEvidenceItem("subject", subject,
                                      f"accepted: Dash commit {sha}"))
        return _Resolution(None, "primary", ev, upstream_sha=sha,
                           sha_method="commit-sha")
    if len(subj_prs) > 1 or len(subj_shas) > 1 or (subj_prs and subj_shas):
        ev.append(MappingEvidenceItem("subject", subject,
                                      f"rejected: multiple upstream PRs referenced ({', '.join(subj_prs)})"))
        return _Resolution(None, None, ev)

    if is_dash and subj_prs:
        pr = int(subj_prs[0])
        ev.append(MappingEvidenceItem("subject", subject,
                                      f"accepted: Dash#{pr} (role=primary)"))
        return _Resolution(pr, "primary", ev)
    if not is_dash:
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
        body_prs = _distinct_upstream_prs(body, upstream_repo)
        body_shas = _DASH_UPSTREAM_SHA.findall(body) if is_dash else []
        if len(body_prs) > 1 or len(body_shas) > 1 or (body_prs and body_shas):
            ev.append(MappingEvidenceItem("body", body.strip()[:200],
                                          f"rejected: multiple upstream references in body"))
            return _Resolution(None, None, ev)
        if body_shas and not body_prs and len(body_shas) == 1:
            sha = body_shas[0].lower()
            ev.append(MappingEvidenceItem("body", body.strip()[:200],
                                          f"accepted: Dash commit {sha}"))
            return _Resolution(None, "primary", ev, upstream_sha=sha,
                               sha_method="commit-sha")
        if len(body_prs) == 1:
            pr = int(body_prs[0])
            ev.append(MappingEvidenceItem("body", body.strip()[:200],
                                          f"accepted: {upstream_name}#{pr} (single body reference)"))
            return _Resolution(pr, "primary", ev)

    # 4. Unmapped -------------------------------------------------------
    ev.append(MappingEvidenceItem("subject", subject,
                                  "rejected: no trailer, subject, or body evidence matched"))
    return _Resolution(None, None, ev)


def _resolution_command(pr: int, upstream_repo: str = "bitcoin/bitcoin",
                        branch: str = "master") -> str:
    if upstream_repo == "dashpay/dash":
        return (
            "git log --first-parent "
            f"--grep='^Merge {upstream_repo}#{pr}\\b' "
            f"--grep='^Merge #{pr}\\b' "
            f"--grep='^Merge pull request #{pr}\\b' "
            f"--grep='\\(#{pr}\\)$' --format=%H {branch}"
        )
    return (
        "git log --merges --first-parent "
        f"--grep='^Merge {upstream_repo}#{pr}\\b' "
        f"--grep='^Merge #{pr}\\b' --format=%H {branch}"
    )


def _sha_resolution_command(sha: str) -> str:
    return f"git rev-parse --verify {sha}^{{commit}}"


def resolve_groups(commits: List[Commit], upstream_repo: str = "bitcoin/bitcoin",
                   upstream_branch: str = "master") -> List[Group]:
    """Map an ordered commit list into ordered mapping groups (DESIGN §4)."""
    groups: List[Group] = []
    primary_by_pr = {}  # pr -> Group
    primary_by_sha = {}  # upstream commit SHA -> Group
    is_dash = upstream_repo == "dashpay/dash"

    for commit in commits:
        res = _resolve_commit(commit, upstream_repo)

        if res.role == "primary":
            if res.upstream_sha:
                if res.upstream_sha in primary_by_sha:
                    target = primary_by_sha[res.upstream_sha]
                    target.commits.append(commit)
                    target.roles.append("supplement")
                    continue
                g = Group(
                    key=f"dash:{res.upstream_sha[:12]}",
                    state="ok",
                    commits=[commit],
                    roles=["primary"],
                    upstream_sha=res.upstream_sha,
                    upstream_repo=upstream_repo,
                    upstream_branch=upstream_branch,
                    resolution_method=res.sha_method,
                    resolution_command=_sha_resolution_command(res.upstream_sha),
                    upstream_verified=False,
                )
                groups.append(g)
                primary_by_sha[res.upstream_sha] = g
                continue
            if res.pr in primary_by_pr:
                if is_dash:
                    target = primary_by_pr[res.pr]
                    target.commits.append(commit)
                    target.roles.append("supplement")
                    continue
                # Two primaries for the same upstream PR -> ambiguous (unmapped).
                ev = list(res.evidence)
                ev.append(MappingEvidenceItem(
                    "subject", commit.subject,
                    f"rejected: duplicate primary for {('Dash' if is_dash else 'bitcoin')}#{res.pr} "
                    f"(already claimed by {primary_by_pr[res.pr].commits[0].sha})"))
                groups.append(_unmapped_group(commit, ev, upstream_repo,
                                              upstream_branch))
                continue
            g = Group(
                key=f"{'dash' if is_dash else 'bitcoin'}#{res.pr}",
                state="ok",
                commits=[commit],
                roles=["primary"],
                upstream_pr=res.pr,
                upstream_repo=upstream_repo,
                upstream_branch=upstream_branch,
                resolution_method="merge-log-grep",
                resolution_command=_resolution_command(
                    res.pr, upstream_repo, upstream_branch
                ),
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
                    f"rejected: supplement names {('Dash' if is_dash else 'bitcoin')}#{res.pr} which has no "
                    f"preceding primary in the branch"))
                groups.append(_unmapped_group(commit, ev, upstream_repo,
                                              upstream_branch))
            else:
                target.commits.append(commit)
                target.roles.append("supplement")

        else:
            groups.append(_unmapped_group(commit, res.evidence, upstream_repo,
                                          upstream_branch))

    return groups


def _unmapped_group(commit: Commit, evidence: List[MappingEvidenceItem],
                    upstream_repo: str = "bitcoin/bitcoin",
                    upstream_branch: str = "master") -> Group:
    return Group(
        key=f"unmapped:{commit.sha[:12]}",
        state="unmapped",
        commits=[commit],
        roles=["unmapped"],
        mapping_evidence=evidence,
        upstream_repo=upstream_repo,
        upstream_branch=upstream_branch,
    )


def resolve_upstream(group: Group, upstream_repo, branch: str = "master") -> None:
    """Resolve a mapped group against its configured upstream mirror.

    If ``upstream_repo`` is None the group stays 'ok' but *unverified*
    (``merge_sha: null``, ``verified: false``) with the exact
    ``resolution_command`` recorded — the fixture/offline representation.

    With a mirror: exactly one merge match -> verified. Zero or >1 -> E1
    ``upstream-unresolved`` (never guessed). Dash commit-SHA references are
    resolved directly with ``rev-parse``.
    """
    if group.state != "ok":
        return
    if upstream_repo is None:
        group.upstream_verified = False
        group.merge_sha = None
        group.merge_parent1 = None
        return
    if group.upstream_sha:
        try:
            sha = upstream_repo.rev_parse(group.upstream_sha)
        except GitError:
            group.state = "upstream-unresolved"
            group.resolution_method = "unresolved"
            group.merge_sha = None
            group.merge_parent1 = None
            group.upstream_verified = False
            group.upstream_candidates = []
            return
        group.merge_sha = sha
        group.merge_parent1 = upstream_repo.parent(sha, 1)
        group.upstream_title = upstream_repo.commit_subject(sha)
        group.upstream_verified = True
        return
    if group.upstream_pr is None:
        return
    candidates = upstream_repo.find_merge_commits(
        group.upstream_pr, branch, group.upstream_repo
    )
    if len(candidates) == 1:
        merge = candidates[0]
        group.merge_sha = merge
        group.merge_parent1 = upstream_repo.parent(merge, 1)
        group.upstream_verified = True
        group.upstream_title = _strip_merge_prefix(
            upstream_repo.commit_subject(merge), group.upstream_pr,
            group.upstream_repo,
        )
    else:
        group.state = "upstream-unresolved"
        group.resolution_method = "unresolved"
        group.merge_sha = None
        group.merge_parent1 = None
        group.upstream_verified = False
        group.upstream_candidates = candidates


def _strip_merge_prefix(subject: str, pr: int,
                        upstream_repo: str = "bitcoin/bitcoin") -> str:
    if upstream_repo == "dashpay/dash":
        squash_suffix = f" (#{pr})"
        if subject.endswith(squash_suffix):
            return subject[:-len(squash_suffix)]
    prefixes = [f"Merge {upstream_repo}#{pr}: "]
    if upstream_repo == "bitcoin/bitcoin":
        prefixes.append(f"Merge #{pr}: ")
    for prefix in prefixes:
        if subject.startswith(prefix):
            return subject[len(prefix):]
    return subject
