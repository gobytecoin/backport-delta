"""Generator orchestration: git plumbing -> resolve -> extract -> manifest.

This is the only module that touches both git mirrors and the pure assembly
layer. It never checks out or executes PR content (all reads go through the
hardened :class:`GitRepo`).
"""

from __future__ import annotations

from typing import List, Optional, Tuple

from .build import GroupExtraction, build_manifest
from .extractor import extract_side
from .gitutil import GitError, GitRepo
from .model import Commit, Group
from .resolver import resolve_groups, resolve_upstream


class GenerateError(RuntimeError):
    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


def _load_commits(dash: GitRepo, base_sha: str, head_sha: str) -> List[Commit]:
    shas = dash.rev_list_first_parent(base_sha, head_sha)
    commits = []
    for sha in shas:
        commits.append(Commit(sha=sha, subject=dash.commit_subject(sha),
                              message=dash.commit_message(sha)))
    return commits


def generate(
    dash: GitRepo,
    bitcoin: Optional[GitRepo],
    repo_slug: str,
    pr: int,
    head_sha: str,
    base_branch: str,
    base_sha: str,
    generated_at: str,
    generator_version: str,
    matcher: dict,
    upstream_branch: str = "master",
    base_sha_status: Optional[str] = None,
) -> dict:
    """Produce a canonical manifest dict for one backport PR head."""
    source = {
        "repo": repo_slug,
        "pr": pr,
        "head_sha": head_sha,
        "base_branch": base_branch,
        "base_sha": base_sha,
    }
    if base_sha_status:
        source["base_sha_status"] = base_sha_status
    generator = {"version": generator_version}

    # E3: a real merge commit inside the PR range breaks the linear-squash
    # assumption; refuse rather than silently mis-slice (no partial silence).
    if dash.has_merge_in_range(base_sha, head_sha):
        return build_manifest(source, generator, matcher, [], generated_at,
                              run_state="error",
                              run_error=("E3", "merge commit inside PR range"))

    try:
        commits = _load_commits(dash, base_sha, head_sha)
    except GitError as e:
        return build_manifest(source, generator, matcher, [], generated_at,
                              run_state="error", run_error=("E4", str(e)))

    groups = resolve_groups(commits)
    order = [g.key for g in groups]

    extractions: List[GroupExtraction] = []
    any_bad = False
    for group in groups:
        resolve_upstream(group, bitcoin, upstream_branch)
        if group.state != "ok":
            any_bad = True
            extractions.append((group, [], [], []))
            continue
        try:
            ext = _extract_group(dash, bitcoin, group)
        except GitError as e:
            return build_manifest(source, generator, matcher, [], generated_at,
                                  run_state="error", run_error=("E4", str(e)))
        extractions.append(ext)

    run_state = "partial" if any_bad else "ok"
    return build_manifest(source, generator, matcher, extractions,
                          generated_at, run_state=run_state, group_order=order)


def _extract_group(dash: GitRepo, bitcoin: Optional[GitRepo],
                   group: Group) -> GroupExtraction:
    primary = group.commits[0]
    primary_parent = dash.parent(primary.sha, 1)
    dash_files = extract_side(dash, primary_parent, primary.sha)

    upstream_files = []
    if bitcoin is not None and group.merge_sha:
        upstream_files = extract_side(bitcoin, group.merge_parent1, group.merge_sha)

    supplements: List[Tuple[str, list]] = []
    for commit, role in zip(group.commits[1:], group.roles[1:]):
        if role != "supplement":
            continue
        supp_parent = dash.parent(commit.sha, 1)
        supplements.append((commit.sha, extract_side(dash, supp_parent, commit.sha)))

    return (group, upstream_files, dash_files, supplements)
