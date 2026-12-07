"""Reader for the user-authored `config.toml` (D3).

The main window and hand edits write the file; tokenvoiced only reads it, here. A bad
value keeps its default and adds a problem, which `/state` reports. Sections the app owns
(`[hotkeys]`, `[tokenvoiced]`) and unknown keys are ignored.

    [playback]
    pause_on_leave = true   # "Pause when I leave the terminal", off by default

    [voices]                # the default voice per reply language (S9)
    en = "anna"
    de = "michael"

    [storage]               # reply history (S9)
    max_mb = 20             # 5 to 1000
    idle_days = 7           # a session idle this long is forgotten; 1 to 365
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import store
from . import voices as catalog
from .filestamp import stamp

MAX_MB = (5, 1000)
IDLE_DAYS = (1, 365)
# What the app's pickers offer; a value set by hand in the file is shown alongside.
MAX_MB_CHOICES = (5, 10, 20, 50, 100, 200, 500, 1000)
IDLE_DAYS_CHOICES = (1, 3, 7, 14, 30, 90, 365)


@dataclass(frozen=True)
class Config:
    pause_on_leave: bool = False
    voices: dict[str, str] = field(default_factory=dict)  # language → voice id, only the set ones
    max_mb: int = store.MAX_TOTAL_BYTES // 1_000_000
    idle_days: int = store.IDLE_EXPIRY_S // 86400


def load(path: Path) -> tuple[Config, list[str]]:
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except FileNotFoundError:
        return Config(), []
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:  # not UTF-8 → UnicodeDecodeError
        return Config(), [f"config.toml: {exc}"]

    problems: list[str] = []
    playback = _section(data, "playback", problems)
    pause_on_leave = playback.get("pause_on_leave", Config.pause_on_leave)
    if not isinstance(pause_on_leave, bool):
        problems.append("playback.pause_on_leave must be true or false")
        pause_on_leave = Config.pause_on_leave

    chosen: dict[str, str] = {}
    for lang, vid in _section(data, "voices", problems).items():
        if lang not in catalog.MODELS:
            problems.append(f"voices.{lang}: TokenVoice doesn't speak that language")
        elif not isinstance(vid, str) or vid not in catalog.IDS:
            problems.append(f'voices.{lang}: "{vid}" isn\'t a TokenVoice voice')
        else:
            chosen[lang] = vid

    storage = _section(data, "storage", problems)
    max_mb = _whole(storage, "max_mb", Config.max_mb, MAX_MB, problems)
    idle_days = _whole(storage, "idle_days", Config.idle_days, IDLE_DAYS, problems)
    return Config(pause_on_leave, chosen, max_mb, idle_days), problems


def _section(data: dict, name: str, problems: list[str]) -> dict:
    value = data.get(name, {})
    if not isinstance(value, dict):
        problems.append(f"{name} must be a section")
        return {}
    return value


def _whole(section: dict, key: str, default: int, bounds: tuple[int, int], problems: list[str]) -> int:
    value = section.get(key, default)
    lo, hi = bounds
    if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
        problems.append(f"storage.{key} must be a whole number from {lo} to {hi}")
        return default
    return value


class ConfigWatcher:
    """Notices edits by the file's stamp (mtime, size, inode); call `changed()` on every tick."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._stamp = stamp(self.path)
        self.current = load(self.path)

    def changed(self) -> tuple[Config, list[str]] | None:
        now = stamp(self.path)
        if now == self._stamp:
            return None
        self._stamp = now
        self.current = load(self.path)
        return self.current
