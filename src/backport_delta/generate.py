"""Generator orchestration: git plumbing -> resolve -> extract -> manifest.

This is the only module that touches both git mirrors and the pure assembly
layer. It never checks out or executes PR content (all reads go through the
hardened :class:`GitRepo`).
"""

from __future__ import annotations

from typing import List, Optional, Set, Tuple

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


def _load_commits(target: GitRepo, base_sha: str, head_sha: str,
                  ignored_merges: Optional[Set[str]] = None) -> List[Commit]:
    shas = target.rev_list_first_parent(base_sha, head_sha)
    commits = []
    for sha in shas:
        if ignored_merges and sha in ignored_merges:
            continue
        commits.append(Commit(sha=sha, subject=target.commit_subject(sha),
                              message=target.commit_message(sha)))
    return commits


def generate(
    target: GitRepo,
    upstream: Optional[GitRepo],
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
    upstream_repo: str = "bitcoin/bitcoin",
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

    # E3: refuse internal merges, but ignore a merge that only brings the
    # target base branch into the PR head.
    sync_merges = set()
    for merge_sha in target.merge_commits_in_range(base_sha, head_sha):
        second_parent = target.parent(merge_sha, 2)
        if second_parent == base_sha:
            sync_merges.add(merge_sha)
            continue
        try:
            second_parent_is_base = (
                target.merge_base(second_parent, base_branch) == second_parent
            )
        except GitError:
            second_parent_is_base = False
        if second_parent_is_base:
            sync_merges.add(merge_sha)
        else:
            return build_manifest(source, generator, matcher, [], generated_at,
                                  run_state="error",
                                  run_error=("E3", "merge commit inside PR range"))

    try:
        commits = _load_commits(target, base_sha, head_sha, sync_merges)
    except GitError as e:
        return build_manifest(source, generator, matcher, [], generated_at,
                              run_state="error", run_error=("E4", str(e)))

    groups = resolve_groups(commits, upstream_repo, upstream_branch)
    order = [g.key for g in groups]

    extractions: List[GroupExtraction] = []
    any_bad = False
    for group in groups:
        resolve_upstream(group, upstream, upstream_branch)
        if group.state != "ok":
            any_bad = True
            extractions.append((group, [], [], []))
            continue
        try:
            ext = _extract_group(target, upstream, group)
        except GitError as e:
            return build_manifest(source, generator, matcher, [], generated_at,
                                  run_state="error", run_error=("E4", str(e)))
        extractions.append(ext)

    run_state = "partial" if any_bad else "ok"
    return build_manifest(source, generator, matcher, extractions,
                          generated_at, run_state=run_state, group_order=order)


def _extract_group(target: GitRepo, upstream: Optional[GitRepo],
                   group: Group) -> GroupExtraction:
    primary = group.commits[0]
    primary_parent = target.parent(primary.sha, 1)
    target_files = extract_side(target, primary_parent, primary.sha)

    upstream_files = []
    if upstream is not None and group.merge_sha:
        upstream_files = extract_side(upstream, group.merge_parent1, group.merge_sha)

    supplements: List[Tuple[str, list]] = []
    for commit, role in zip(group.commits[1:], group.roles[1:]):
        if role != "supplement":
            continue
        supp_parent = target.parent(commit.sha, 1)
        supplements.append((commit.sha, extract_side(target, supp_parent, commit.sha)))

    return (group, upstream_files, target_files, supplements)
