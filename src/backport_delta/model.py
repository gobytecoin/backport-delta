"""Internal data model for the backport-delta generator.

These dataclasses are the intermediate representation between the git
plumbing layer and the manifest writer. They are deliberately plain: no
behaviour beyond construction, so every transformation is an explicit,
testable function elsewhere in the package.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class ChangeBlock:
    """A maximal contiguous run of removed/added lines within one git hunk.

    A single ``@@`` hunk from ``git diff-tree -p`` may contain several such
    runs separated by context; each becomes its own ChangeBlock (and, after
    matching, its own difference). Line contents never include the leading
    ``+``/``-``/`` `` sign — that is stripped at parse time.
    """

    header: str  # the containing @@ hunk header, verbatim
    removed_raw: List[str] = field(default_factory=list)
    added_raw: List[str] = field(default_factory=list)
    context_before: List[str] = field(default_factory=list)
    context_after: List[str] = field(default_factory=list)


@dataclass
class FilePatch:
    """One file's worth of change on a single side (upstream or target)."""

    old_path: Optional[str]
    new_path: Optional[str]
    state: str = "ok"  # ok | skipped-binary | skipped-oversize
    skip_reason: str = ""
    blocks: List[ChangeBlock] = field(default_factory=list)

    @property
    def path(self) -> Optional[str]:
        """The display/pairing path: the post-image path when present."""
        return self.new_path or self.old_path


@dataclass
class Commit:
    sha: str
    subject: str
    message: str = ""


@dataclass
class MappingEvidenceItem:
    source: str  # trailer | subject | body
    value: str
    outcome: str


@dataclass
class Group:
    """A resolved (or unresolved) upstream PR/commit effect vs. target commits."""

    key: str
    state: str  # ok | unmapped | upstream-unresolved
    commits: List[Commit] = field(default_factory=list)
    roles: List[str] = field(default_factory=list)  # parallel to commits
    upstream_pr: Optional[int] = None
    upstream_sha: Optional[str] = None
    upstream_repo: str = "bitcoin/bitcoin"
    upstream_branch: str = "master"
    upstream_title: Optional[str] = None
    mapping_evidence: List[MappingEvidenceItem] = field(default_factory=list)
    # upstream resolution
    merge_sha: Optional[str] = None
    merge_parent1: Optional[str] = None
    resolution_method: str = "unresolved"  # merge-log-grep | trailer-sha | unresolved
    resolution_command: str = ""
    upstream_verified: bool = False
    upstream_candidates: Optional[List[str]] = None
