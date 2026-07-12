"""Patch extractor: git plumbing patch text -> FilePatch/ChangeBlock (DESIGN §3.2.4).

Parses ``git diff-tree -M --unified=3 -p`` output (the stable plumbing form,
*not* porcelain ``git show``) into per-file, per-change-block structures. A
single ``@@`` hunk is split into maximal contiguous change runs, each with the
context lines immediately adjacent to it, so the manifest's per-difference
context_before/after have a well-defined meaning.

Binary files and oversized files are detected and marked skipped (E5) rather
than parsed; their patch content is never emitted.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from .gitutil import GitRepo
from .model import ChangeBlock, FilePatch

# Per-file cap (DESIGN §9.5 / E5). 1 MiB.
MAX_FILE_BYTES = 1024 * 1024


def _strip_prefix(path: str) -> str:
    if path.startswith("a/") or path.startswith("b/"):
        return path[2:]
    return path


def _split_blocks(header: str, body: List[str]) -> List[ChangeBlock]:
    """Split one hunk body into contiguous change blocks with adjacent context."""
    # Classify each line into ('ctx'|'del'|'add'|'skip', text).
    classified = []
    for line in body:
        if not line:
            # A wholly empty string is only ever the trailing-newline artifact
            # of splitting the patch text (a real blank context line is " ").
            classified.append(("skip", ""))
            continue
        tag, rest = line[0], line[1:]
        if tag == " ":
            classified.append(("ctx", rest))
        elif tag == "-":
            classified.append(("del", rest))
        elif tag == "+":
            classified.append(("add", rest))
        elif tag == "\\":
            classified.append(("skip", rest))  # "\ No newline at end of file"
        else:
            classified.append(("ctx", rest))

    # Segment into runs of context vs change.
    segments = []  # (kind, [ (tag,text) ])
    for tag, text in classified:
        if tag == "skip":
            continue
        kind = "ctx" if tag == "ctx" else "chg"
        if segments and segments[-1][0] == kind:
            segments[-1][1].append((tag, text))
        else:
            segments.append((kind, [(tag, text)]))

    blocks: List[ChangeBlock] = []
    for idx, (kind, items) in enumerate(segments):
        if kind != "chg":
            continue
        before = segments[idx - 1][1] if idx > 0 and segments[idx - 1][0] == "ctx" else []
        after = (
            segments[idx + 1][1]
            if idx + 1 < len(segments) and segments[idx + 1][0] == "ctx"
            else []
        )
        removed = [t for tag, t in items if tag == "del"]
        added = [t for tag, t in items if tag == "add"]
        blocks.append(
            ChangeBlock(
                header=header,
                removed_raw=removed,
                added_raw=added,
                context_before=[t for _, t in before],
                context_after=[t for _, t in after],
            )
        )
    return blocks


def parse_patch(patch_text: str) -> List[FilePatch]:
    """Parse unified diff text into FilePatch entries (no size/binary lookup)."""
    files: List[FilePatch] = []
    cur: Optional[FilePatch] = None
    hunk_header: Optional[str] = None
    hunk_body: List[str] = []

    def flush_hunk():
        nonlocal hunk_header, hunk_body
        if cur is not None and hunk_header is not None:
            cur.blocks.extend(_split_blocks(hunk_header, hunk_body))
        hunk_header = None
        hunk_body = []

    lines = patch_text.split("\n")
    for line in lines:
        if line.startswith("diff --git "):
            flush_hunk()
            cur = FilePatch(old_path=None, new_path=None)
            files.append(cur)
            # Default path guess from the header (overridden by ---/+++ below).
            rest = line[len("diff --git ") :]
            half = len(rest) // 2
            # Best-effort: "a/PATH b/PATH"; refined by ---/+++ when present.
            if " b/" in rest:
                a_part, _, b_part = rest.partition(" b/")
                cur.old_path = _strip_prefix(a_part.strip())
                cur.new_path = _strip_prefix("b/" + b_part.strip())
            _ = half
            continue
        if cur is None:
            continue
        if line.startswith("Binary files ") or line.startswith("GIT binary patch"):
            flush_hunk()
            cur.state = "skipped-binary"
            cur.skip_reason = "binary file in patch"
            cur.blocks = []
            continue
        if line.startswith("rename from "):
            cur.old_path = line[len("rename from ") :]
            continue
        if line.startswith("rename to "):
            cur.new_path = line[len("rename to ") :]
            continue
        if line.startswith("--- "):
            flush_hunk()
            p = line[4:]
            cur.old_path = None if p == "/dev/null" else _strip_prefix(p)
            continue
        if line.startswith("+++ "):
            p = line[4:]
            cur.new_path = None if p == "/dev/null" else _strip_prefix(p)
            continue
        if line.startswith("@@"):
            flush_hunk()
            # header is the "@@ -a,b +c,d @@[ heading]" line, verbatim.
            hunk_header = line
            hunk_body = []
            continue
        if hunk_header is not None:
            # Body line (may be '', ' ...', '+...', '-...', '\...').
            hunk_body.append(line)
            continue
    flush_hunk()
    return files


def extract_side(repo: GitRepo, parent: str, commit: str) -> List[FilePatch]:
    """Full extraction for one side: parse patch, then apply binary/oversize
    marking using the raw diff-tree blob sizes (E5)."""
    oversize: Dict[str, int] = {}
    for status, sha_b, new_path, _old in repo.diff_tree_raw(parent, commit):
        if not new_path:
            continue
        size = repo.blob_size(sha_b)
        if size > MAX_FILE_BYTES:
            oversize[new_path] = size

    patches = parse_patch(repo.diff_tree_patch(parent, commit))
    for fp in patches:
        if fp.state != "ok":
            continue
        key = fp.new_path or ""
        if key in oversize:
            fp.state = "skipped-oversize"
            fp.skip_reason = f"file exceeds {MAX_FILE_BYTES} bytes ({oversize[key]})"
            fp.blocks = []
    return patches
