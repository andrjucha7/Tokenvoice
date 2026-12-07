"""The private part of the public export (S30, founder decisions Q7 and Q10): removes the paths that
stay private from the staged copy, and turns each Markdown reference to them into plain text, so no
public file points at a file that is not there.

    python3 -I scripts/export_links.py <stage> <private path>...

A reference is a Markdown link `[text](target)` or a path in backticks, such as `../research/x.md`.
It is resolved against the file's folder, then against the repo root; a bare file name also matches
a private path that is a single file, such as `vision.md`. A link becomes its text; a path in backticks becomes a short label
(LABELS), such as "the research notes (not public)". Public targets, web links and anchors stay.
"""

from __future__ import annotations  # export_public.sh runs this on /usr/bin/python3, 3.9

import os
import re
import shutil
import sys
from pathlib import Path

# What a reader sees instead of a reference to a file that stays private, by path prefix.
LABELS = {
    "docs/research": "the research notes",
    "spikes": "the spike code",
    "docs/product/pricing.md": "the retired pricing page",
    "docs/architecture/README.md": "the decision record",
    "docs/product/vision.md": "the product vision",
    "docs/product/brainstorm.md": "the brainstorm",
    "docs/BUILD-PLAN.md": "the build plan",
    ".hive.toml": "the hive settings",
}
LINK = re.compile(r"\[([^\]\n]*)\]\(([^)\s]+)\)")
CODE = re.compile(r"`([^`\s]+)`")


def _under(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + "/")


def _files(tree: Path) -> list:
    return sorted(p.relative_to(tree).as_posix() for p in tree.rglob("*")
                  if p.is_file() and ".git" not in p.relative_to(tree).parts)


def _named(private: list, private_paths) -> dict:
    """{file name: path} of the private paths that are single files: a bare `vision.md` means one of them."""
    return {f.rsplit("/", 1)[-1]: f for f in private if f in set(private_paths)}


def _status(rel: str, target: str, existing: set, private: list, named: dict) -> tuple:
    """("ok"|"missing"|"private", the private file it means)."""
    target = target.split("#", 1)[0]
    if not target or "://" in target or target.startswith(("mailto:", "~", "/", "<", "$")):
        return "ok", None
    target = target.rstrip("/")
    cands = [os.path.normpath(os.path.join(os.path.dirname(rel), target)), os.path.normpath(target)]
    if any(c in existing or any(_under(e, c) for e in existing) for c in cands):
        return "ok", None
    for c in cands:
        hit = next((f for f in private if _under(f, c)), None)
        if hit:
            return "private", hit
    if "/" not in target and target in named:
        return "private", named[target]
    return "missing", None


def label(private_file: str) -> str:
    for prefix, text in LABELS.items():
        if _under(private_file, prefix):
            return text + " (not public)"
    return "a file that is not public"


def rewrite(tree: Path, private: list, private_paths) -> int:
    """Turns every reference to a private file in the tree's Markdown into plain text; returns how many."""
    existing = set(_files(tree))
    named = _named(private, private_paths)
    changed = 0
    for rel in sorted(f for f in existing if f.endswith(".md")):
        path = tree / rel
        text = path.read_text()

        def link(m):
            nonlocal changed
            if _status(rel, m.group(2), existing, private, named)[0] != "private":
                return m.group(0)
            changed += 1
            return m.group(1)

        def code(m):
            nonlocal changed
            state, hit = _status(rel, m.group(1), existing, private, named)
            if state != "private":
                return m.group(0)
            changed += 1
            return label(hit)

        new = CODE.sub(code, LINK.sub(link, text))
        if new != text:
            path.write_text(new)
    return changed


def export_tree(tree: Path, private_paths: list) -> int:
    """Removes the private paths from the staged copy, then rewrites the references to them."""
    private = [f for f in _files(tree) if any(_under(f, p) for p in private_paths)]
    for p in private_paths:
        target = tree / p
        if target.is_dir():
            shutil.rmtree(target)
        elif target.exists():
            target.unlink()
    return rewrite(tree, private, private_paths)


def dangling(tree: Path, private: list, private_paths=None) -> list:
    """`path:line: target` for each Markdown link to a missing file and each reference to a private one.
    `private` lists the private files; `private_paths` the paths given to the export (default: the same)."""
    existing = set(_files(tree))
    named = _named(private, private if private_paths is None else private_paths)
    found = []
    for rel in sorted(f for f in existing if f.endswith(".md")):
        for n, line in enumerate((tree / rel).read_text().splitlines(), 1):
            for m in LINK.finditer(line):
                if _status(rel, m.group(2), existing, private, named)[0] != "ok":
                    found.append(f"{rel}:{n}: {m.group(2)}")
            for m in CODE.finditer(line):
                if _status(rel, m.group(1), existing, private, named)[0] == "private":
                    found.append(f"{rel}:{n}: {m.group(1)}")
    return found


if __name__ == "__main__":
    n = export_tree(Path(sys.argv[1]), sys.argv[2:])
    print(f"rewrote {n} references to files that are not public")
