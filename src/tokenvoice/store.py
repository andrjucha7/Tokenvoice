"""Reply history on disk, with hard caps.

One JSON file per session under `<root>/sessions/`. Caps hold after every call:
10 replies per session, 50 KB per reply (truncated), 20 MB in total (oldest replies
evicted first), and sessions idle for 7 days are dropped.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .textprep import Prepared

MAX_PER_SESSION = 10
MAX_REPLY_BYTES = 50_000
MAX_TOTAL_BYTES = 20_000_000
IDLE_EXPIRY_S = 7 * 86400


@dataclass
class Reply:
    id: str
    session_id: str
    created: float
    title: str
    lang: str
    text: str
    truncated: bool = False


@dataclass
class SessionGroup:
    session: dict
    replies: list[Reply] = field(default_factory=list)  # newest first


class Store:
    def __init__(self, root: Path | str, max_total_bytes: int = MAX_TOTAL_BYTES):
        self.root = Path(root)
        self.dir = self.root / "sessions"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.max_total = max_total_bytes
        self.idle_s = IDLE_EXPIRY_S
        self._lock = threading.RLock()
        self._groups: dict[str, SessionGroup] = {}
        self._sizes: dict[str, int] = {}
        self._load()

    # ---------- public ----------

    def add(self, session_meta: dict, text: str, prepared: Prepared, now: float) -> Reply:
        with self._lock:
            body, truncated = _truncate(text or "", MAX_REPLY_BYTES)
            sid = str(session_meta["id"])
            g = self._group(session_meta, now)
            reply = Reply(uuid.uuid4().hex[:12], sid, now, prepared.title, prepared.lang, body, truncated)
            g.replies.insert(0, reply)
            del g.replies[MAX_PER_SESSION:]
            self._write(sid)
            self.prune(now)
            return reply

    def touch_session(self, session_meta: dict, now: float) -> None:
        """Update a known session's metadata (branch changes, etc.). Unknown sessions are
        not persisted until they produce a reply."""
        with self._lock:
            sid = str(session_meta["id"])
            if sid in self._groups:
                self._group(session_meta, now)
                self._write(sid)

    def get(self, reply_id: str) -> Reply | None:
        with self._lock:
            for g in self._groups.values():
                for r in g.replies:
                    if r.id == reply_id:
                        return r
            return None

    def repeats(self, sid: str, text: str) -> bool:
        """Whether `text` is the session's latest stored reply, as it would be stored (D9)."""
        with self._lock:
            g = self._groups.get(str(sid))
            return bool(g and g.replies) and g.replies[0].text == _truncate(text or "", MAX_REPLY_BYTES)[0]

    def language(self, sid: str) -> str:
        """The session's language: its latest reply's, or English before its first."""
        with self._lock:
            g = self._groups.get(str(sid))
            return g.replies[0].lang if g and g.replies else "en"

    def delete_session(self, sid: str) -> None:
        """Remove a session's history and its file (a revoke, D8)."""
        with self._lock:
            self._drop(str(sid))

    def recent(self) -> list[SessionGroup]:
        with self._lock:
            groups = [g for g in self._groups.values() if g.replies]
            groups.sort(key=lambda g: g.replies[0].created, reverse=True)
            return [SessionGroup(dict(g.session), list(g.replies)) for g in groups]

    def set_limits(self, max_total_bytes: int, idle_s: float) -> None:
        """The limits from config.toml's [storage]; the next prune or add applies them."""
        with self._lock:
            self.max_total = max_total_bytes
            self.idle_s = idle_s

    def prune(self, now: float) -> None:
        with self._lock:
            for sid, g in list(self._groups.items()):
                if now - g.session.get("last_active", 0) > self.idle_s:
                    self._drop(sid)
            while self.total_bytes() > self.max_total:
                oldest = min(
                    ((g.replies[-1].created, sid) for sid, g in self._groups.items() if g.replies),
                    default=None,
                )
                if oldest is None:
                    break
                sid = oldest[1]
                self._groups[sid].replies.pop()
                if self._groups[sid].replies:
                    self._write(sid)
                else:
                    self._drop(sid)

    def total_bytes(self) -> int:
        return sum(self._sizes.values())

    # ---------- internals ----------

    def _group(self, session_meta: dict, now: float) -> SessionGroup:
        sid = str(session_meta["id"])
        g = self._groups.setdefault(sid, SessionGroup({"id": sid}))
        g.session.update({k: v for k, v in session_meta.items() if v is not None})
        g.session["id"] = sid
        g.session["last_active"] = now
        return g

    def _path(self, sid: str) -> Path:
        safe = re.sub(r"[^A-Za-z0-9_-]", "_", sid)[:64]
        digest = hashlib.sha1(sid.encode()).hexdigest()[:8]
        return self.dir / f"{safe}-{digest}.json"

    def _write(self, sid: str) -> None:
        g = self._groups[sid]
        data = json.dumps({"session": g.session, "replies": [asdict(r) for r in g.replies]})
        path = self._path(sid)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(data, encoding="utf-8")
        os.replace(tmp, path)
        self._sizes[sid] = len(data.encode())

    def _drop(self, sid: str) -> None:
        self._groups.pop(sid, None)
        self._sizes.pop(sid, None)
        try:
            self._path(sid).unlink()
        except FileNotFoundError:
            pass

    def _load(self) -> None:
        for path in self.dir.glob("*.json"):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                session = raw["session"]
                replies = [Reply(**r) for r in raw["replies"]]
            except (ValueError, KeyError, TypeError):
                continue
            sid = str(session["id"])
            if self._path(sid) != path:
                continue
            self._groups[sid] = SessionGroup(session, replies)
            self._sizes[sid] = path.stat().st_size


def _truncate(text: str, limit: int) -> tuple[str, bool]:
    raw = text.encode("utf-8")
    if len(raw) <= limit:
        return text, False
    return raw[:limit].decode("utf-8", errors="ignore"), True
