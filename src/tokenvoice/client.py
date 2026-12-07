"""Paths, the token, and a tiny stdlib client for tokenvoiced.

Used by the CLI, the wrapper and the hooks, so it imports nothing heavy.
"""

from __future__ import annotations

import json
import os
import secrets
import urllib.error
import urllib.request
from pathlib import Path

from . import DEFAULT_PORT


def data_dir() -> Path:
    override = os.environ.get("TOKENVOICE_HOME")
    if override:
        return Path(override)
    return Path.home() / "Library" / "Application Support" / "TokenVoice"


LEGACY_NAME = "AgentVoice"  # the app's name before TokenVoice


def migrate_legacy_data(new: Path) -> bool:
    """Move the old AgentVoice folder next to `new` into place, once.

    Leaves a symlink at the old path so hook commands installed under the old name keep
    working. Does nothing if `new` already exists or there is no old folder. The app does
    the same at launch (Paths.migrateLegacyData); whichever runs first wins.
    """
    old = new.parent / LEGACY_NAME
    if new.exists() or old.is_symlink() or not old.is_dir():
        return False
    old.rename(new)
    old.symlink_to(new, target_is_directory=True)
    return True


def port() -> int:
    return int(os.environ.get("TOKENVOICE_PORT") or DEFAULT_PORT)


def token_path() -> Path:
    return data_dir() / "token"


def ensure_token() -> str:
    """Create the token file (0600) if missing and return the token."""
    path = token_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        return path.read_text().strip()
    except FileNotFoundError:
        pass
    tok = secrets.token_urlsafe(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(tok)
    return tok


def read_token() -> str | None:
    try:
        return token_path().read_text().strip()
    except OSError:
        return None


class Unreachable(Exception):
    pass


def call(method: str, path: str, body: dict | None = None, timeout: float = 2.0) -> dict:
    """Raises Unreachable when tokenvoiced isn't running or the token is missing."""
    tok = read_token()
    if not tok:
        raise Unreachable("no token; is tokenvoiced running?")
    data = json.dumps(body or {}).encode() if method != "GET" else None
    req = urllib.request.Request(
        f"http://127.0.0.1:{port()}{path}",
        data=data,
        method=method,
        headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        try:
            return {"error": json.loads(exc.read()).get("error"), "status": exc.code}
        except ValueError:
            return {"error": str(exc), "status": exc.code}
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise Unreachable(str(exc)) from exc


def fire(method: str, path: str, body: dict | None = None, timeout: float = 0.3) -> bool:
    """Fire and forget: never raises, gives up after `timeout`."""
    try:
        call(method, path, body, timeout)
        return True
    except Exception:
        return False
