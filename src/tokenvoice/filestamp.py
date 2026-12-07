"""Noticing that a file changed without reading it: one check for `config.toml` and `hosts.json`.

The stamp is (mtime, size, inode). The inode catches a file replaced by an atomic write
(written to a temp file and renamed over), which can keep the old size and mtime.
"""

from __future__ import annotations

import os
from pathlib import Path


def stamp(path: Path | str) -> tuple[int, int, int] | None:
    """The file's stamp, or None when it can't be stat'ed (missing, for one)."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size, st.st_ino)
