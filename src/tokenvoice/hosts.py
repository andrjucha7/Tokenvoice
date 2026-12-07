"""Registered remote hosts (a VPS the Mac SSHes into).

Each host has its own token. The file keeps only the token's sha256, is 0600, and is
reread when it changes, so `tokenvoice remote forget` takes effect in a running daemon.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
from pathlib import Path

from .filestamp import stamp


NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Hosts:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._stamp: tuple | None = None
        self._data: dict[str, dict] = {}

    # ---------- reading ----------

    def _load(self) -> dict[str, dict]:
        now = stamp(self.path)
        if now is None:
            self._stamp, self._data = None, {}
            return self._data
        if now != self._stamp:
            try:
                data = json.loads(self.path.read_text())
                self._data = data if isinstance(data, dict) else {}
            except (OSError, ValueError):
                self._data = {}
            self._stamp = now
        return self._data

    def names(self) -> list[str]:
        with self._lock:
            return sorted(self._load())

    def match_token(self, token: str) -> str | None:
        """The host this token belongs to, or None."""
        want = _digest(token)
        with self._lock:
            for name, h in self._load().items():
                if hmac.compare_digest(str(h.get("token_sha256", "")), want):
                    return name
        return None

    def find(self, user: str | None, hostname: str, port: int) -> str | None:
        """The host registered for this ssh destination, or None."""
        with self._lock:
            for name, h in self._load().items():
                if h.get("hostname") == hostname and int(h.get("port", 22)) == int(port) and h.get("user") == user:
                    return name
        return None

    # ---------- writing ----------

    def add(self, name: str, dest: dict, token: str | None = None) -> str:
        """Registers (or re-registers) a host and returns its new token. An older token stops working."""
        if not NAME.match(name):
            raise ValueError("a host name is letters, digits, '.', '_' or '-'")
        token = token or secrets.token_urlsafe(32)
        with self._lock:
            data = dict(self._load())
            data[name] = {
                "user": dest.get("user"), "hostname": dest["hostname"], "port": int(dest.get("port", 22)),
                "token_sha256": _digest(token),
            }
            self._write(data)
        return token

    def forget(self, name: str) -> bool:
        with self._lock:
            data = dict(self._load())
            if data.pop(name, None) is None:
                return False
            self._write(data)
        return True

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)
        self._stamp = None
        self._load()
