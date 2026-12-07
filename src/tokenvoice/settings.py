"""tokenvoiced's own runtime state, kept in `<data dir>/settings.json` (D3, D8, D16).

Voice on/off, speed, volume, muted session ids, revoked session ids with their revoke
time, and each session's own voice (S10). Only tokenvoiced writes this file (fitness #14); the
app changes these values through the API. Reading never raises: a missing or broken file gives
the defaults, and a bad field falls back to its own default, logged. A file from before the
schema version (S9) loads with its values kept. Keys it doesn't know are ignored, such as the
voice session S11 saved before D24, and the next save leaves them out.
"""

from __future__ import annotations

import json
import logging
import math
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path

from . import voices

log = logging.getLogger(__name__)

VERSION = 1
SPEEDS = (0.75, 1.0, 1.25, 1.5, 1.75, 2.0)
VOLUMES = tuple(range(10, 101, 10))


@dataclass(frozen=True)
class Settings:
    voice: bool = True
    speed: float = 1.0  # one of SPEEDS
    volume: int = 100  # percent, one of VOLUMES
    muted: frozenset[str] = frozenset()
    revoked: dict[str, float] = field(default_factory=dict)  # session id -> when it was revoked
    session_voices: dict[str, str] = field(default_factory=dict)  # session id -> catalog voice id


class SettingsFile:
    def __init__(self, root: Path | str):
        self.path = Path(root) / "settings.json"
        self._lock = threading.Lock()

    def load(self) -> Settings:
        with self._lock:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return Settings()
            except (OSError, ValueError) as e:
                log.warning("settings.json unreadable, using the defaults: %s", e)
                return Settings()
        if not isinstance(raw, dict):
            log.warning("settings.json is not an object, using the defaults")
            return Settings()
        return _parse(raw)

    def save(self, s: Settings) -> None:
        data = {
            "version": VERSION,
            "voice": s.voice,
            "speed": s.speed,
            "volume": s.volume,
            "muted": sorted(s.muted),
            "revoked": dict(sorted(s.revoked.items())),
            "session_voices": dict(sorted(s.session_voices.items())),
        }
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data), encoding="utf-8")
            os.replace(tmp, self.path)


def _parse(raw: dict) -> Settings:
    d = Settings()
    out = {}

    def take(key, ok, fallback):
        if key not in raw:
            return fallback
        if ok(raw[key]):
            return raw[key]
        log.warning("settings.json: bad %s %r, using %r", key, raw[key], fallback)
        return fallback

    out["voice"] = take("voice", lambda v: isinstance(v, bool), d.voice)
    out["speed"] = float(take("speed", lambda v: _number(v) and v in SPEEDS, d.speed))
    out["volume"] = int(take("volume", lambda v: _number(v) and v in VOLUMES, d.volume))
    muted = take("muted", lambda v: isinstance(v, list), [])
    out["muted"] = frozenset(m for m in muted if isinstance(m, str))
    if bad := [m for m in muted if not isinstance(m, str)]:
        log.warning("settings.json: dropped bad muted entries %r", bad)
    revoked = take("revoked", lambda v: isinstance(v, dict), {})
    out["revoked"] = {k: float(t) for k, t in revoked.items() if _number(t)}
    if bad := {k: t for k, t in revoked.items() if not _number(t)}:
        log.warning("settings.json: dropped bad revoked entries %r", bad)
    session_voices = take("session_voices", lambda v: isinstance(v, dict), {})
    out["session_voices"] = {k: v for k, v in session_voices.items() if _voice(v)}
    if bad := {k: v for k, v in session_voices.items() if not _voice(v)}:
        log.warning("settings.json: dropped bad session_voices entries %r", bad)
    return Settings(**out)


def _voice(v) -> bool:
    return isinstance(v, str) and v in voices.IDS


def _number(v) -> bool:
    """A finite number: json.loads accepts Infinity and NaN, which would never expire."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
