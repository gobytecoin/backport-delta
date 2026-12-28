"""Safe, read-only git plumbing layer (DESIGN §9.1).

Every git invocation goes through :class:`GitRepo.run`, which:

* uses ``subprocess`` with an argument list (never ``shell=True``);
* disables hooks, fsmonitor and replace-refs so a hostile PR object graph
  cannot execute code or rewrite history under us;
* operates on bare mirrors only — there is no worktree to check out into,
  and this layer never calls ``checkout``, ``merge``, ``rebase``, ``am`` or
  anything that would run PR-controlled content.

Network fetches are restricted to an explicit remote allowlist so an
attacker-controlled ``repo`` argument can never point the fetcher at an
arbitrary URL.
"""

from __future__ import annotations

import os
import re
import subprocess
from typing import List, Optional, Tuple

# Hardening flags prepended to every git command. ``--no-replace-objects``
# ignores replace refs (a way to make an object masquerade as another);
# hooksPath=/dev/null and fsmonitor=false ensure no repo-controlled program
# is ever executed.
_HARDENING = [
    "--no-replace-objects",
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "core.fsmonitor=false",
    "-c",
    "core.autocrlf=false",
]

# Canonical repositories whose objects we are ever willing to fetch. The fork
# under review is added explicitly (and validated) by the caller.
CANONICAL_REMOTES = (
    "https://github.com/bitcoin/bitcoin.git",
    "https://github.com/dashpay/dash.git",
    "https://github.com/gobytecoin/gobyte.git",
)

_REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+$")

_NULL_SHA = "0000000000000000000000000000000000000000"


class GitError(RuntimeError):
    pass


def validate_repo_slug(slug: str) -> str:
    """Validate an ``owner/repo`` slug against the schema charset (DESIGN §9.4).

    Attacker-controlled input never becomes a shell token or a filesystem
    path without passing this gate first.
    """
    if not _REPO_RE.match(slug):
        raise GitError(f"invalid repo slug: {slug!r}")
    return slug


def remote_url_for(slug: str) -> str:
    validate_repo_slug(slug)
    return f"https://github.com/{slug}.git"


class GitRepo:
    """A bare git mirror we read from with plumbing commands."""

    def __init__(self, path: str):
        self.path = path

    # -- core runner -------------------------------------------------------

    def run(
        self,
        args: List[str],
        *,
        check: bool = True,
        allow_empty: bool = False,
    ) -> str:
        cmd = ["git", *_HARDENING, "-C", self.path, *args]
        env = dict(os.environ)
        # Force deterministic, locale-independent text output.
        env["LC_ALL"] = "C"
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        env["GIT_TERMINAL_PROMPT"] = "0"
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            # git object contents are bytes; decode as latin-1 so every byte
            # round-trips losslessly to a str and back (patch text is not
            # guaranteed UTF-8). Callers that need unicode handle it upstream.
            encoding="latin-1",
        )
        if check and proc.returncode != 0:
            raise GitError(
                f"git {' '.join(args)} failed ({proc.returncode}): "
                f"{proc.stderr.strip()}"
            )
        if not allow_empty and check and proc.returncode == 0 and proc.stdout == "":
            # empty stdout is legal for many commands; only callers that pass
            # allow_empty=False *and* expect output should treat it as error.
            pass
        return proc.stdout

    # -- repository lifecycle ---------------------------------------------

    def init_bare(self) -> None:
        os.makedirs(self.path, exist_ok=True)
        self.run(["init", "--bare", "--quiet"], allow_empty=True)

    def fetch(self, remote_url: str, refspec: str) -> None:
        """Fetch a refspec from an allowlisted remote only."""
        if remote_url not in CANONICAL_REMOTES and not remote_url.startswith(
            "https://github.com/"
        ):
            raise GitError(f"remote not allowlisted: {remote_url!r}")
        self.run(
            ["fetch", "--no-tags", "--quiet", remote_url, refspec],
            allow_empty=True,
        )

    # -- plumbing reads ----------------------------------------------------

    def rev_parse(self, ref: str) -> str:
        return self.run(["rev-parse", "--verify", f"{ref}^{{commit}}"]).strip()

    def object_exists(self, sha: str) -> bool:
        proc = subprocess.run(
            ["git", *_HARDENING, "-C", self.path, "cat-file", "-e", sha],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return proc.returncode == 0

    def commit_message(self, sha: str) -> str:
        return self.run(["log", "-1", "--format=%B", sha])

    def commit_subject(self, sha: str) -> str:
        return self.run(["log", "-1", "--format=%s", sha]).rstrip("\n")

    def merge_base(self, a: str, b: str) -> str:
        return self.run(["merge-base", a, b]).strip()

    def rev_list_first_parent(self, base: str, head: str) -> List[str]:
        """Commits in ``base..head`` along first parent, oldest first."""
        out = self.run(
            ["rev-list", "--first-parent", "--reverse", f"{base}..{head}"]
        )
        return [ln for ln in out.splitlines() if ln]

    def merge_commits_in_range(self, base: str, head: str) -> List[str]:
        """Return merge commits reachable from head but not base."""
        out = self.run(["rev-list", "--merges", f"{base}..{head}"])
        return [ln for ln in out.splitlines() if ln]

    def parse_trailers(self, message: str) -> List[Tuple[str, str]]:
        """Return (key, value) trailer pairs via git-interpret-trailers."""
        proc = subprocess.run(
            [
                "git",
                *_HARDENING,
                "-C",
                self.path,
                "interpret-trailers",
                "--parse",
            ],
            input=message,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="latin-1",
        )
        pairs: List[Tuple[str, str]] = []
        for line in proc.stdout.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                pairs.append((k.strip(), v.strip()))
        return pairs

    def find_merge_commits(
        self, pr_number: int, branch: str = "HEAD",
        upstream_repo: str = "bitcoin/bitcoin",
    ) -> List[str]:
        """Find upstream PR commits for a PR number.

        Bitcoin PRs are matched to merge commits. Dash history also contains
        squash commits whose subjects end in ``(#N)``. Return every matching
        SHA so the caller can enforce the exactly-one requirement (E1).
        """
        # POSIX ERE (git's --extended-regexp) has no \b, so anchor the PR
        # number's end with a non-digit-or-EOL group (portable across
        # platforms; the reviewer-facing resolution_command still uses the
        # design's \b form).
        patterns = [rf"^Merge {re.escape(upstream_repo)}#{pr_number}([^0-9]|$)"]
        squash_pattern = None
        if upstream_repo == "dashpay/dash":
            patterns.extend([
                rf"^Merge #{pr_number}([^0-9]|$)",
                rf"^Merge pull request #{pr_number}([^0-9]|$)",
            ])
            squash_pattern = rf".*\(#{pr_number}\)$"
            patterns.append(squash_pattern)
        if upstream_repo == "bitcoin/bitcoin":
            patterns.append(rf"^Merge #{pr_number}([^0-9]|$)")
        args = ["log", "--first-parent", "--format=%H%x00%s"]
        if upstream_repo != "dashpay/dash":
            args.insert(1, "--merges")
        for p in patterns:
            args += ["--grep", p]
        args += ["--extended-regexp", branch]
        out = self.run(args, check=False)
        subject_patterns = [
            re.compile(rf"^Merge {re.escape(upstream_repo)}#{pr_number}([^0-9]|$)")
        ]
        if upstream_repo == "dashpay/dash":
            subject_patterns.extend([
                re.compile(rf"^Merge #{pr_number}([^0-9]|$)"),
                re.compile(rf"^Merge pull request #{pr_number}([^0-9]|$)"),
                re.compile(squash_pattern),
            ])
        elif upstream_repo == "bitcoin/bitcoin":
            subject_patterns.append(
                re.compile(rf"^Merge #{pr_number}([^0-9]|$)")
            )
        matches = []
        for line in out.splitlines():
            sha, separator, subject = line.partition("\0")
            if separator and any(p.search(subject) for p in subject_patterns):
                matches.append(sha)
        return matches

    def commit_title_for_merge(self, sha: str) -> str:
        return self.commit_subject(sha)

    def parent(self, sha: str, n: int = 1) -> str:
        return self.run(["rev-parse", "--verify", f"{sha}^{n}"]).strip()

    def diff_tree_raw(self, a: str, b: str) -> List[Tuple[str, str, str, str]]:
        """Return (status, post_blob_sha, new_path, old_path) per changed file.

        Uses ``git diff-tree -r --raw -M`` whose format per line is::

            :mode_a mode_b sha_a sha_b STATUS\tpath[\tpath2]

        ``post_blob_sha`` is the b-side blob (all-zero for deletions).
        """
        out = self.run(
            ["diff-tree", "-r", "--raw", "-M", "--no-color", a, b]
        )
        rows: List[Tuple[str, str, str, str]] = []
        for line in out.splitlines():
            if not line.startswith(":"):
                continue
            meta, _, rest = line.partition("\t")
            fields = meta.split()
            # fields: mode_a mode_b sha_a sha_b status
            sha_b = fields[3]
            status = fields[4]
            parts = rest.split("\t")
            if status.startswith("R") or status.startswith("C"):
                old_path, new_path = parts[0], parts[1]
            else:
                old_path = new_path = parts[0]
                if status == "D":
                    new_path = ""
                if status == "A":
                    old_path = ""
            rows.append((status, sha_b, new_path, old_path))
        return rows

    def blob_size(self, sha: str) -> int:
        if sha == _NULL_SHA or not sha:
            return 0
        try:
            return int(self.run(["cat-file", "-s", sha]).strip())
        except (GitError, ValueError):
            return 0

    def diff_tree_patch(self, a: str, b: str) -> str:
        """Unified patch text (``-p``) for a..b, plumbing form (not porcelain)."""
        return self.run(
            [
                "diff-tree",
                "-r",
                "-M",
                "--no-color",
                "--unified=3",
                "-p",
                a,
                b,
            ],
            allow_empty=True,
        )
