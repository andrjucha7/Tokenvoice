"""The secret scan of the public export (S30): fails a tree that holds a key, a token, a secret file or
a personal email address. scripts/export_public.sh runs it on the export before the commit.

    python3 -I scripts/scan_export.py <tree>
    python3 -I scripts/scan_export.py --repo <repo> <tree>

The rules are in scripts/scan_rules.py. With --repo, every author and committer email in that repo's
history (except noreply ones) counts as personal, and a file whose bytes equal a file that was a
secret file anywhere in the history is caught under any name. A problem reads
`<path>[:<line>]: <rule>`, without the secret itself.
"""

from __future__ import annotations  # export_public.sh runs this on /usr/bin/python3, 3.9

import fnmatch
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scan_rules import (ALLOWED_EMAILS, CONTENT_RULES, EMAIL, PUBLIC_EMAILS, SECRET_DIRS,  # noqa: E402
                        SECRET_FILES, SECRET_PATHS)


def secret_path(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    return (any(fnmatch.fnmatchcase(name, p) for p in SECRET_FILES) or rel in SECRET_PATHS
            or any(rel.startswith(d) for d in SECRET_DIRS))


def _files(tree: Path) -> list:
    return sorted(p for p in tree.rglob("*") if p.is_file() and ".git" not in p.relative_to(tree).parts)


def _blob_ids(tree: Path, files: list) -> list:
    if not files:
        return []
    r = subprocess.run(["git", "hash-object", "--no-filters", "--stdin-paths"], input="\n".join(map(str, files)),
                       capture_output=True, text=True, check=True, cwd=tree)
    return r.stdout.split()


def _email_problem(address: str, personal: set):
    low = address.lower()
    if low in personal:
        return "personal email address"
    if PUBLIC_EMAILS.match(address) or low in ALLOWED_EMAILS:
        return None
    return "email address"


def scan(tree: Path, personal_emails=frozenset(), secret_blobs=None) -> list:
    personal = {e.lower() for e in personal_emails}
    problems = []
    files = _files(tree)
    blobs = _blob_ids(tree, files) if secret_blobs else [""] * len(files)
    for f, blob in zip(files, blobs):
        rel = f.relative_to(tree).as_posix()
        if secret_path(rel):
            problems.append(f"{rel}: secret file")
            continue  # never read
        if secret_blobs and blob in secret_blobs:
            problems.append(f"{rel}: the content of {secret_blobs[blob]}")
            continue
        data = f.read_bytes()
        if b"\0" in data[:8192]:
            continue  # fonts and images
        for n, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
            for name, rx in CONTENT_RULES:
                if rx.search(line):
                    problems.append(f"{rel}:{n}: {name}")
            for m in EMAIL.finditer(line):
                why = _email_problem(m.group(0), personal)
                if why:
                    problems.append(f"{rel}:{n}: {why}")
    return problems


def from_history(repo: Path):
    """(the personal emails of every author and committer, {blob id: path} of every secret file ever)."""
    def git(*args, stdin=None) -> str:
        return subprocess.run(["git", "-C", str(repo), *args], input=stdin, capture_output=True, text=True,
                              check=True).stdout
    emails = {e.strip().lower() for e in git("log", "--all", "--format=%ae%n%ce").splitlines() if e.strip()}
    emails = {e for e in emails if not PUBLIC_EMAILS.match(e)}
    blobs = {}
    for line in git("rev-list", "--all", "--objects").splitlines():
        oid, _, path = line.partition(" ")
        if path and secret_path(path):
            blobs[oid] = path
    if blobs:  # a folder's tree object matches by path too; only blobs are file contents
        kinds = git("cat-file", "--batch-check=%(objectname) %(objecttype)", stdin="\n".join(blobs))
        blobs = {o: blobs[o] for o, kind in (l.split() for l in kinds.splitlines()) if kind == "blob"}
    return emails, blobs


def main(argv: list) -> int:
    emails, blobs = set(), {}
    if argv[:1] == ["--repo"]:
        emails, blobs = from_history(Path(argv[1]))
        argv = argv[2:]
    if len(argv) != 1:
        print("usage: scan_export.py [--repo <repo>] <tree>", file=sys.stderr)
        return 2
    problems = scan(Path(argv[0]).resolve(), emails, blobs)
    print("\n".join(problems) if problems else "secret scan: ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
