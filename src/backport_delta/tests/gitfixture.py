"""Build real (deterministic) git repositories in a temp dir for e2e tests.

SHAs are reproducible: author/committer identity and dates are pinned, so the
same scripted history yields byte-identical commit hashes on every run and on
every machine. This lets golden-manifest tests assert byte equality (DESIGN
§11.1) without checking in binary fixtures or hitting the network.

These are *trusted test fixtures*: we use ordinary worktrees/porcelain to build
them. The generator under test still only ever reads them via hardened
plumbing — it never checks anything out.
"""

from __future__ import annotations

import os
import subprocess

_ENV = {
    "GIT_AUTHOR_NAME": "Fixture", "GIT_AUTHOR_EMAIL": "fix@example.com",
    "GIT_COMMITTER_NAME": "Fixture", "GIT_COMMITTER_EMAIL": "fix@example.com",
    "GIT_AUTHOR_DATE": "2020-01-01T00:00:00 +0000",
    "GIT_COMMITTER_DATE": "2020-01-01T00:00:00 +0000",
    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
    "LC_ALL": "C",
}


def _git(cwd, *args):
    env = dict(os.environ)
    env.update(_ENV)
    r = subprocess.run(["git", "-C", cwd, *args], stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, encoding="utf-8", env=env)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {r.stderr}")
    return r.stdout.strip()


class RepoBuilder:
    def __init__(self, path, branch="trunk"):
        self.path = path
        os.makedirs(path, exist_ok=True)
        _git(path, "init", "-q", "-b", branch)

    def write(self, rel, content):
        full = os.path.join(self.path, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as fh:
            fh.write(content)

    def write_bytes(self, rel, data: bytes):
        full = os.path.join(self.path, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as fh:
            fh.write(data)

    def commit(self, subject, files=None, removes=None):
        for rel, content in (files or {}).items():
            self.write(rel, content)
        for rel in (removes or []):
            _git(self.path, "rm", "-q", rel)
        for rel in (files or {}):
            _git(self.path, "add", rel)
        _git(self.path, "commit", "-q", "-m", subject)
        return _git(self.path, "rev-parse", "HEAD")

    def commit_binary(self, subject, rel, data: bytes):
        self.write_bytes(rel, data)
        _git(self.path, "add", rel)
        _git(self.path, "commit", "-q", "-m", subject)
        return _git(self.path, "rev-parse", "HEAD")

    def head(self):
        return _git(self.path, "rev-parse", "HEAD")

    def checkout_new(self, name, start=None):
        if start:
            _git(self.path, "checkout", "-q", "-b", name, start)
        else:
            _git(self.path, "checkout", "-q", "-b", name)

    def checkout(self, name):
        _git(self.path, "checkout", "-q", name)

    def merge_no_ff(self, subject, branch):
        _git(self.path, "merge", "-q", "--no-ff", "-m", subject, branch)
        return _git(self.path, "rev-parse", "HEAD")

    def rename_branch(self, name):
        _git(self.path, "branch", "-m", name)
