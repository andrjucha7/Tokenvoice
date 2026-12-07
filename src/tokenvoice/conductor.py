"""The playback rules.

Every rule from the scope lives here, as `handle(event, now)` plus `state()`:

- The current session is the wrapped session focused last. Only it plays. Leaving the
  terminal (focus-out) keeps it current, so it keeps talking while you're in the browser.
- Focusing another session pauses the current one and makes the new one current; it plays
  its armed or held reply. Coming back resumes where it stopped, with no rewind.
- A reply in a session that isn't current is held; the latest held reply plays on focus-in.
- Nothing plays until a session has been focused. Ending the current session clears it.
- A new prompt stops that session's speech. A new reply plays even if paused.
- Every session speaks, and any voice can be a session's own voice: there is no plan (D24).
- Commands act on the current session only. Play or toggle after a manual pause resumes
  RESUME_REWIND_S earlier. The exception is the test sentence (outside every session):
  while it is loaded and not finished, toggle and pause act on it. A session's focus-in ends it.
- `pause_on_leave` (config.toml, via ConfigChanged) brings back the v1 rule: focus-out
  pauses and clears the current session, replies are then held, and focus-in resumes
  RESUME_REWIND_S earlier (only if it was playing). A change applies at the next focus change.
- Desktop sessions (Claude desktop's Code tab, Codex Desktop: `meta.app` is the app's bundle
  id) have no terminal focus. `AppFocus` (FrontmostWatcher, D15) stands in for it: the app's
  session with the latest prompt or reply becomes current, as on a focus-in. Any other app
  changes nothing, unless `pause_on_leave` is on and the current session is a desktop one;
  then it is a focus-out. A desktop session of the app in front becomes current when it
  registers or the user prompts in it (another tab of the same app).
- `Open` from the overview jumps to the session's terminal and arms the reply; it plays on
  the next focus-in of that session, or right away if the session is already focused.
  An armed reply expires after ARM_TTL_S.
- Voice on/off and per-session mute: a session speaks only when voice is on AND it is not
  muted. Silencing stops speech at once and forgets held and paused replies; un-silencing
  stays quiet until the next reply. While silent nothing plays, not even on request;
  replies are still stored. Voice on/off survives a restart; a mute lasts until the
  session ends.
- `Dismiss` hides a session from `state()` and silences it like a mute until its next
  reply, which shows it again. It is kept in memory only: a restart shows it again.
  `state()` lists dismissed sessions apart, under `dismissed`; `Show` takes a dismiss back,
  and the session stays silent until its next reply.
- `Revoke` hides and silences a session at once; `Undo` within REVOKE_UNDO_S brings it
  back as it was. After that the next `Tick` deletes its history, and a restart inside the
  window deletes it on start. Every event for a revoked id is ignored for REVOKE_IGNORE_S,
  across restarts (D8, D11); then the id is forgotten.
- Speed (SPEEDS) and volume (VOLUMES, percent) are global, apply at once and survive a
  restart. Stepping past either end does nothing; a value off the steps is refused.
- `SpeakTest` (onboarding's "Play a test sentence") parks the current reply and plays
  TEST_SENTENCES[lang] (`voices.PREVIEW` unless given) in the given or configured voice, outside every session: nothing is stored and
  no session owns it, so Play afterwards brings the parked reply back. Voice off doesn't stop it.

The clock comes in only through `now`. Thread-safe.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from . import voices
from . import config
from .config import Config
from .player import Player
from .settings import SPEEDS, VOLUMES, Settings, SettingsFile
from .store import Reply as StoredReply, Store
from .textprep import prepare

RESUME_REWIND_S = 2.0
SEEK_S = 5.0
ARM_TTL_S = 30.0
REVOKE_UNDO_S = 5.0
REVOKE_IGNORE_S = 7 * 86400.0
# The languages and voices tokenvoiced speaks, as /state reports them; fixed at import.
CATALOG = {
    "languages": [{"code": code, "name": m.name, "size_bytes": m.size, "required": m.required} for code, m in voices.MODELS.items()],
    "voices": [{"id": v.id, "name": v.name, "gender": v.gender} for v in voices.VOICES],
    "acknowledgements": voices.acknowledgements(),  # the Acknowledgements screen (fitness #9)
    "storage": {  # the bounds config.py enforces and the choices the app's pickers offer
        "max_mb": {"min": config.MAX_MB[0], "max": config.MAX_MB[1], "choices": list(config.MAX_MB_CHOICES)},
        "idle_days": {"min": config.IDLE_DAYS[0], "max": config.IDLE_DAYS[1], "choices": list(config.IDLE_DAYS_CHOICES)},
    },
}

TEST_REPLY_ID = "speak-test"
TEST_SENTENCES = {
    "en": "Hi, I'm TokenVoice. Your agents' replies will sound like this.",
    "de": "Hallo, ich bin TokenVoice. So klingen die Antworten deiner Agenten.",
    "es": "Hola, soy TokenVoice. Así sonarán las respuestas de tus agentes.",
    "fr": "Bonjour, je suis TokenVoice. Voici comment sonneront les réponses de tes agents.",
}


# ---------- events ----------

@dataclass
class SessionStarted:
    id: str
    meta: dict = field(default_factory=dict)


@dataclass
class SessionEnded:
    id: str


@dataclass
class Focus:
    id: str
    focused: bool
    meta: dict | None = None  # lets a wrapper re-register after a daemon restart


@dataclass
class Prompt:
    id: str
    meta: dict | None = None  # lets a desktop session register with its first prompt


@dataclass
class AppFocus:
    bundle_id: str  # the app now in front (FrontmostWatcher)


@dataclass
class Reply:
    id: str
    text: str
    meta: dict | None = None


@dataclass
class Command:
    action: str  # toggle | pause | play | back | forward | replay | stop


@dataclass
class Open:
    reply_id: str


@dataclass
class Voice:
    on: bool | None  # None toggles


@dataclass
class Mute:
    id: str | None  # None means the focused session
    muted: bool | None  # None toggles


@dataclass
class Dismiss:
    id: str  # hidden from /state until its next reply (in memory only)


@dataclass
class Show:
    id: str  # takes back a dismiss: in the panel again, silent until its next reply


@dataclass
class Revoke:
    id: str  # hidden at once; its history is deleted once REVOKE_UNDO_S pass


@dataclass
class Undo:
    id: str  # takes back a revoke still in its window


@dataclass
class Speed:
    value: float | None = None  # one of SPEEDS
    step: int = 0  # or +1 faster / -1 slower


@dataclass
class Volume:
    value: int | None = None  # percent, one of VOLUMES
    step: int = 0  # or +1 louder / -1 quieter


@dataclass
class ConfigChanged:
    config: Config
    problems: list[str] = field(default_factory=list)


@dataclass
class SpeakTest:
    lang: str | None = None  # None: voices.PREVIEW, the first required language
    voice: str | None = None  # None: the configured voice for `lang`


@dataclass
class LanguageRemoved:
    """A language's files were deleted: a reply playing in it stops (S24)."""
    lang: str


@dataclass
class SetVoice:
    """Give a session its own voice, or None for the language default (S10)."""
    id: str
    voice_id: str | None


@dataclass
class Tick:
    pass


@dataclass
class Finished:
    reply_id: str


COMMANDS = {"toggle", "pause", "play", "back", "forward", "replay", "stop"}


# ---------- state ----------

@dataclass
class _Session:
    id: str
    meta: dict
    live: bool = True
    pending: str | None = None  # latest reply not yet heard
    last: tuple[str, float, bool] | None = None  # (reply_id, position_s, was_playing)
    muted: bool = False
    user_paused: bool = False  # paused by a command: the next resume rewinds
    active: float = 0.0  # when it last had a prompt or reply


@dataclass
class _Revoking:
    until: float
    label: str


@dataclass
class _Armed:
    reply_id: str
    session_id: str
    expires: float


class Conductor:
    def __init__(self, player: Player, store: Store, settings: SettingsFile, jumper=None,
                 installed: Callable[[str], bool] | None = None):
        self.player = player
        self._installed = installed or (lambda lang: True)  # whether a language's model is on disk
        self.store = store
        self.jumper = jumper
        self.settings = settings
        self._lock = threading.RLock()
        self._sessions: dict[str, _Session] = {}
        self._focused: str | None = None  # the current session (focused last)
        self._owner: str | None = None  # session whose reply is loaded in the player
        self._armed: _Armed | None = None
        self._front: str | None = None  # bundle id of the app last reported in front
        self._now = 0.0
        self._config_problems: list[str] = []
        self._config = Config()
        self._dismissed: set[str] = set()
        self._revoking: dict[str, _Revoking] = {}  # revokes still in their undo window
        saved = self.settings.load()
        self._voice = saved.voice
        self._muted_ids: set[str] = set(saved.muted) - set(saved.revoked)
        self._speed = saved.speed
        self._volume = saved.volume
        self._revoked = dict(saved.revoked)  # id -> when; ignored for REVOKE_IGNORE_S
        self._session_voices = dict(saved.session_voices)
        for sid in self._revoked:
            store.delete_session(sid)  # a revoke whose window a restart cut short (D8)
        if self._muted_ids != saved.muted:
            self._save_settings()
        player.speed = self._speed
        player.volume = self._volume / 100
        player.on_finished = self._on_finished

    # ---------- entry point ----------

    def handle(self, event, now: float) -> dict:
        with self._lock:
            self._now = now
            self._expire_arm()
            sid = getattr(event, "id", None)
            if sid in self._revoked and not isinstance(event, Undo):  # D8: ignored for 7 days
                return {"ok": False, "reason": "session was revoked"}
            method = getattr(self, f"_on_{type(event).__name__}")
            return method(event) or {}

    # ---------- handlers ----------

    def _on_SessionStarted(self, e: SessionStarted):
        self._upsert(e.id, e.meta)

    def _on_SessionEnded(self, e: SessionEnded):
        s = self._sessions.get(e.id)
        if s is None:
            return
        s.live = False
        if self._owner == e.id:
            self.player.stop()
            self._owner = None
        if s.muted:
            s.muted = False
            self._muted_ids.discard(e.id)
            self._save_settings()
        if self._focused == e.id:
            self._focused = None
        if self._armed and self._armed.session_id == e.id:
            self._armed = None

    def _on_Focus(self, e: Focus):
        s = self._sessions.get(e.id)
        if s is None:
            if e.meta is None:
                return
            s = self._upsert(e.id, e.meta)
        s.live = True
        if not e.focused:
            if not self._config.pause_on_leave:
                return  # off to the browser: this session stays current and keeps talking
            if self._owner == e.id:
                self._park()
            if self._focused == e.id:
                self._focused = None
            return

        if self._owner is None and self.player.loaded() == TEST_REPLY_ID:
            self.player.stop()  # back in a session: the onboarding's test sentence is over
        previous = self._focused
        if previous and previous != e.id and self._owner == previous:
            self._park()  # switching sessions (or focus-in arrived before the focus-out)
        self._focused = e.id
        if not self._audible(s):
            return

        if self._armed and self._armed.session_id == e.id:
            rid = self._armed.reply_id
            self._armed = None
            if self._start(s, rid, 0.0, play=True):
                return
        if s.pending:
            rid, s.pending = s.pending, None
            if self._start(s, rid, 0.0, play=True):
                return
        if s.last is None or previous == e.id:
            return  # nothing to resume, or it never stopped being current
        rid, pos, was_playing = s.last
        rewind = RESUME_REWIND_S if self._config.pause_on_leave else 0.0
        if self._owner != e.id:
            if was_playing:
                pos = max(0.0, pos - rewind)
            self._start(s, rid, pos, play=was_playing)
        elif was_playing and not self.player.snapshot().playing:
            # Still loaded (nothing else played meanwhile): continue.
            if rewind:
                self.player.seek(-rewind)
            self.player.play()

    def _on_AppFocus(self, e: AppFocus):
        self._front = e.bundle_id
        mine = [s for s in self._sessions.values() if self._in_front(s)]
        if mine:
            self._on_Focus(Focus(max(mine, key=lambda s: s.active).id, True))
        elif self._config.pause_on_leave and self._focused and self._sessions[self._focused].meta.get("app"):
            self._on_Focus(Focus(self._focused, False))  # a wrapped session has its own focus-out

    def _on_Prompt(self, e: Prompt):
        s = self._sessions.get(e.id)
        if s is None:
            if e.meta is None:
                return
            s = self._register(e.id, e.meta)
        elif e.meta:
            s.meta.update(e.meta)
        s.active = self._now
        self._supersede(s)  # the new prompt supersedes what this session said before
        if self._armed and self._armed.session_id == e.id:
            self._armed = None
        if self._in_front(s) and self._focused != e.id:  # cleared first, so nothing old starts
            self._on_Focus(Focus(e.id, True))  # typed in a new Code tab, or another tab of the app

    def _on_Reply(self, e: Reply):
        if self.store.repeats(e.id, e.text):  # a hook fired twice for the same turn (D9)
            return {"ok": False, "reason": "duplicate reply"}
        s = self._sessions.get(e.id)
        if s is None:
            s = self._register(e.id, e.meta or {})
            if self._in_front(s):
                self._on_Focus(Focus(e.id, True))  # a new Code tab's first reply plays at once
        elif e.meta:
            s.meta.update(e.meta)
        s.active = self._now
        prepared = prepare(e.text, fallback=self.store.language(e.id))
        reply = self.store.add(self._meta_for_store(s), e.text, prepared, now=self._now)
        self._dismissed.discard(e.id)
        if not prepared.sentences:
            return {"reply_id": reply.id, "spoken": False}
        if not self._audible(s):
            self._silence(s)
            return {"reply_id": reply.id, "spoken": False}
        if why := self._not_downloaded(reply):
            # It supersedes the session's older reply, as a spoken one would: play and focus
            # bring back nothing older, and the card shows this reply's note.
            self._supersede(s)
            return {"reply_id": reply.id, "spoken": False, "reason": why}
        if self._focused == e.id:
            self._start(s, reply.id, 0.0, play=True)
            return {"reply_id": reply.id, "spoken": True}
        self._supersede(s)
        s.pending = reply.id
        return {"reply_id": reply.id, "spoken": False, "held": True}

    def _on_Command(self, e: Command):
        if e.action not in COMMANDS:
            raise ValueError(f"unknown command {e.action!r}")
        # The test sentence plays outside every session: toggle and pause act on it directly
        # (the Listen page's play/pause button). "play" still brings back the parked reply.
        snap = self.player.snapshot()
        if self._owner is None and snap.reply_id == TEST_REPLY_ID and not snap.finished \
                and e.action in ("toggle", "pause"):
            if snap.playing:
                self.player.pause()
            elif e.action == "toggle":
                self.player.play()
            return {"ok": True}
        sid = self._focused
        if sid is None:
            return {"ok": False, "reason": "no focused session"}
        s = self._sessions[sid]
        if not self._audible(s):
            return {"ok": False, "reason": self._silent_reason(s)}

        if e.action == "replay":
            rid = self._latest_reply(s)
            if rid is None:
                return {"ok": False, "reason": "nothing to replay"}
            s.pending = None
            if not self._start(s, rid, 0.0, play=True):
                return {"ok": False, "reason": self._not_downloaded(self.store.get(rid)) or "nothing to replay"}
            return {"ok": True}

        if self._owner != sid:
            # Bring this session's reply into the player first.
            if s.pending:
                rid, at, s.pending = s.pending, 0.0, None
            elif s.last:
                rid, at, _ = s.last
            elif e.action in ("toggle", "play") and (rid := self._latest_reply(s)):
                at = 0.0
            else:
                return {"ok": False, "reason": "nothing loaded"}
            if not self._start(s, rid, at, play=False):
                return {"ok": False, "reason": self._not_downloaded(self.store.get(rid)) or "nothing loaded"}

        playing = self.player.snapshot().playing
        action = ("pause" if playing else "play") if e.action == "toggle" else e.action
        if action == "pause":
            self.player.pause()
            s.user_paused = True
        elif action == "play" and not playing:
            if s.user_paused:
                self.player.seek(-RESUME_REWIND_S)
            s.user_paused = False
            self.player.play()
        elif action == "back":
            self.player.seek(-SEEK_S)
        elif action == "forward":
            self.player.seek(+SEEK_S)
        elif action == "stop":
            self.player.stop()
            self._owner = None
            s.last = None
        return {"ok": True}

    def _on_Open(self, e: Open):
        reply = self.store.get(e.reply_id)
        if reply is None:
            return {"ok": False, "reason": "unknown reply"}
        s = self._sessions.get(reply.session_id)
        if s is None or not s.live:
            return {"ok": False, "reason": "session is not running"}
        self._dismissed.discard(s.id)  # opening a reply asks for the session back (an implicit Show)
        jump =self.jumper.jump(s.meta) if self.jumper else "none"
        if not self._audible(s):
            return {"ok": True, "jump": jump, "silent": True}
        if why := self._not_downloaded(reply):
            return {"ok": True, "jump": jump, "reason": why}
        if self._focused == s.id:
            self._start(s, reply.id, 0.0, play=True)
            return {"ok": True, "jump": jump, "playing": True}
        self._armed = _Armed(reply.id, s.id, self._now + ARM_TTL_S)
        return {"ok": True, "jump": jump, "armed": True}

    def _on_Voice(self, e: Voice):
        self._voice = (not self._voice) if e.on is None else bool(e.on)
        if not self._voice:
            for s in self._sessions.values():
                self._silence(s)
        self._save_settings()
        return {"voice": self._voice}

    def _on_Mute(self, e: Mute):
        sid = e.id or self._shown_focus()
        if sid is None:
            return {"ok": False, "reason": "no focused session"}
        s = self._sessions.get(sid)
        if s is None:
            return {"ok": False, "reason": "unknown session"}
        s.muted = (not s.muted) if e.muted is None else bool(e.muted)
        if s.muted:
            self._silence(s)
            self._muted_ids.add(sid)
        else:
            self._muted_ids.discard(sid)
        self._save_settings()
        return {"ok": True, "session": sid, "muted": s.muted}

    def _on_Dismiss(self, e: Dismiss):
        if not self._known(e.id):
            return {"ok": False, "reason": "unknown session"}
        self._dismissed.add(e.id)
        if s := self._sessions.get(e.id):
            self._silence(s)
        return {"ok": True, "session": e.id}

    def _on_Show(self, e: Show):
        if not self._known(e.id):
            return {"ok": False, "reason": "unknown session"}
        if e.id not in self._dismissed:
            return {"ok": False, "reason": "not dismissed"}
        self._dismissed.discard(e.id)
        return {"ok": True, "session": e.id}

    def _on_Revoke(self, e: Revoke):
        if not self._known(e.id):
            return {"ok": False, "reason": "unknown session"}
        if s := self._sessions.get(e.id):
            self._silence(s)
        until = self._now + REVOKE_UNDO_S
        self._revoking[e.id] = _Revoking(until, self._label(e.id))
        self._revoked[e.id] = self._now
        self._save_settings()
        return {"ok": True, "session": e.id, "until": until}

    def _on_Undo(self, e: Undo):
        r = self._revoking.get(e.id)
        if r is None or self._now >= r.until:
            return {"ok": False, "reason": "nothing to undo"}  # a late one waits for the tick to delete
        del self._revoking[e.id]
        del self._revoked[e.id]
        self._save_settings()
        return {"ok": True, "session": e.id}

    def _on_Speed(self, e: Speed):
        value = _pick(SPEEDS, self._speed, e.value, e.step)
        if value is None:
            return {"ok": False, "reason": "speed must be one of " + ", ".join(f"{x:g}" for x in SPEEDS)}
        self._speed = value
        self.player.speed = value
        self._save_settings()
        return {"speed": value}

    def _on_Volume(self, e: Volume):
        value = _pick(VOLUMES, self._volume, e.value, e.step)
        if value is None:
            return {"ok": False, "reason": "volume must be 10 to 100 in steps of 10"}
        self._volume = value
        self.player.volume = value / 100
        self._save_settings()
        return {"volume": value}

    def _on_ConfigChanged(self, e: ConfigChanged):
        self._config = e.config
        self._config_problems = list(e.problems)
        self.store.set_limits(e.config.max_mb * 1_000_000, e.config.idle_days * 86400)
        self.store.prune(self._now)

    def _on_SetVoice(self, e: SetVoice):
        if not self._known(e.id):
            return {"ok": False, "reason": "unknown session"}
        if e.voice_id is None:
            self._session_voices.pop(e.id, None)
        else:
            self._session_voices[e.id] = e.voice_id
        self._save_settings()
        return {"ok": True, "session": e.id, "voice_id": e.voice_id}

    def _configured_voice(self, lang: str) -> str:
        """The configured default voice for `lang`, else the built-in one."""
        return self._config.voices.get(lang) or voices.default_for(lang).id

    def _speaking_voice(self, wanted: str | None, lang: str) -> str:
        """The voice to speak in: `wanted` (a session's own, or the one a preview asks for), else
        the configured one. The server, config and settings only let catalog voices through."""
        return wanted or self._configured_voice(lang)

    def _on_SpeakTest(self, e: SpeakTest):
        if self._owner:
            self._park()
        lang = e.lang or voices.PREVIEW
        prepared = prepare(TEST_SENTENCES[lang])
        self.player.load(TEST_REPLY_ID, prepared.sentences, lang, voice_id=self._speaking_voice(e.voice, lang), at=0.0)
        self._owner = None
        self.player.play()
        return {"ok": True, "reply_id": TEST_REPLY_ID}

    def test_timeline(self) -> dict | None:
        """The test sentence's levels and sentence times for the Listen page, or None when
        another reply (or nothing) is loaded."""
        with self._lock:
            if self.player.loaded() != TEST_REPLY_ID:
                return None
            return self.player.timeline()

    def _on_Tick(self, e: Tick):
        for sid, r in list(self._revoking.items()):
            if self._now >= r.until:
                self._delete(sid)
        expired = [sid for sid, at in self._revoked.items() if self._now - at >= REVOKE_IGNORE_S]
        for sid in expired:
            self._delete(sid)  # in case the window never closed (no tick in between)
            del self._revoked[sid]
        if expired:
            self._save_settings()

    def _on_Finished(self, e: Finished):
        if self._owner and self._owner in self._sessions:
            s = self._sessions[self._owner]
            if s.last is None or s.last[0] == e.reply_id:
                s.last = (e.reply_id, self.player.position(), False)

    def _on_finished(self, reply_id: str) -> None:
        # Called from the audio thread.
        self.handle(Finished(reply_id), self._now)

    # ---------- state ----------

    def session_meta(self, sid: str) -> dict | None:
        """A copy of a live session's meta, or None if it ended or the conductor never saw it."""
        with self._lock:
            s = self._sessions.get(sid)
            return dict(s.meta) if s and s.live else None

    def state(self) -> dict:
        with self._lock:
            snap = self.player.snapshot()
            groups = {g.session["id"]: g for g in self.store.recent()}
            order = list(groups)
            for sid, s in self._sessions.items():
                if s.live and sid not in groups:
                    order.append(sid)
            sessions, dismissed = [], []
            for sid in order:
                if sid in self._revoked:
                    continue
                g = groups.get(sid)
                s = self._sessions.get(sid)
                meta = dict(g.session if g else {})
                if s:
                    meta.update(s.meta)
                (dismissed if sid in self._dismissed else sessions).append({
                    "id": sid,
                    "label": label(meta),
                    "path": meta.get("cwd", ""),
                    "live": bool(s and s.live),
                    "focused": sid == self._shown_focus(),  # a dismissed session is never the current one
                    "pending": s.pending if s else None,
                    "muted": bool(s and s.muted),
                    "voice_id": self._session_voices.get(sid),
                    "replies": [
                        {"id": r.id, "title": r.title or "(no text)", "created": r.created, "lang": r.lang}
                        for r in (g.replies if g else [])
                    ],
                })
            return {
                "voice": self._voice,
                "speed": self._speed,
                "volume": self._volume,
                "focused": self._shown_focus(),
                "now_playing": {
                    "reply_id": snap.reply_id,
                    "session_id": self._owner,
                    "playing": snap.playing,
                    "position_s": snap.position_s,
                    "buffered_s": snap.buffered_s,
                    "done": snap.done,
                    "finished": snap.finished,  # done and played to the end
                    "sentence": snap.sentence,
                    "error": snap.error,
                },
                "armed": self._armed.reply_id if self._armed else None,
                "pause_on_leave": self._config.pause_on_leave,
                "config_problems": list(self._config_problems),
                "config": {
                    "pause_on_leave": self._config.pause_on_leave,
                    "voices": {lang: self._configured_voice(lang) for lang in voices.MODELS},
                    "max_mb": self._config.max_mb,
                    "idle_days": self._config.idle_days,
                },
                "catalog": CATALOG,
                "synth": self.player.synth.status(),
                "sessions": sessions,
                "dismissed": dismissed,  # hidden from the panel until their next reply (S17 lists them)
                "revoking": [{"id": sid, "label": r.label, "until": r.until} for sid, r in self._revoking.items()],
            }

    # ---------- helpers ----------

    def _upsert(self, sid: str, meta: dict) -> _Session:
        s = self._sessions.get(sid)
        if s is None:
            s = self._sessions[sid] = _Session(sid, dict(meta), muted=sid in self._muted_ids)
        else:
            s.meta.update(meta)
            s.live = True
        self.store.touch_session(self._meta_for_store(s), now=self._now)
        return s

    def _register(self, sid: str, meta: dict) -> _Session:
        """A session first heard of from a hook: live only if its meta says so (a desktop app)."""
        s = self._upsert(sid, meta)
        s.live = bool(meta.get("live", False))
        return s

    def _stored_meta(self, sid: str) -> dict | None:
        """The session's meta as `store` keeps it, or None when it has no history."""
        return next((dict(g.session) for g in self.store.recent() if g.session["id"] == sid), None)

    def _known(self, sid: str) -> bool:
        return sid in self._sessions or self._stored_meta(sid) is not None

    def _in_front(self, s: _Session) -> bool:
        """A live desktop session whose app is the one last reported in front."""
        return s.live and self._front is not None and s.meta.get("app") == self._front

    def _meta_for_store(self, s: _Session) -> dict:
        keep = ("cwd", "branch", "harness", "terminal", "tty", "pane_id", "panel_id", "bundle_id", "remote_host",
                "app")
        return {"id": s.id, **{k: s.meta.get(k) for k in keep}}

    def _hidden(self, sid: str) -> bool:
        """Dismissed or revoked: out of /state's `sessions` and never spoken."""
        return sid in self._dismissed or sid in self._revoked

    def _shown_focus(self) -> str | None:
        """The focused session, unless it is hidden (a mute without an id must not reach it)."""
        return None if self._focused is None or self._hidden(self._focused) else self._focused

    def _audible(self, s: _Session) -> bool:
        return self._voice and not s.muted and not self._hidden(s.id)

    def _silent_reason(self, s: _Session) -> str:
        if not self._voice:
            return "voice is off"
        if s.id in self._revoked:
            return "session was revoked"
        return "session is muted" if s.muted else "session is dismissed"

    def _supersede(self, s: _Session) -> None:
        """Stop this session's speech and forget its held or paused reply."""
        if self._owner == s.id:
            self.player.stop()
            self._owner = None
        s.pending = None
        s.last = None

    def _silence(self, s: _Session) -> None:
        """Stop this session's speech and forget anything held, paused or armed for it."""
        self._supersede(s)
        if self._armed and self._armed.session_id == s.id:
            self._armed = None

    def _save_settings(self) -> None:
        self.settings.save(Settings(
            voice=self._voice,
            speed=self._speed,
            volume=self._volume,
            muted=frozenset(self._muted_ids),
            revoked=dict(self._revoked),
            session_voices=dict(self._session_voices),
        ))

    def _delete(self, sid: str) -> None:
        """Commit a revoke: forget the session and delete its history."""
        self._revoking.pop(sid, None)
        self._sessions.pop(sid, None)
        self._dismissed.discard(sid)
        if self._focused == sid:
            self._focused = None
        if sid in self._muted_ids or sid in self._session_voices:
            self._muted_ids.discard(sid)
            self._session_voices.pop(sid, None)
            self._save_settings()
        self.store.delete_session(sid)

    def _label(self, sid: str) -> str:
        meta = self._stored_meta(sid) or {}
        if s := self._sessions.get(sid):
            meta.update(s.meta)
        return label(meta)

    def _on_LanguageRemoved(self, e: LanguageRemoved):
        """Stop a reply playing in the removed language where it is; play brings it back once
        the language is downloaded again. The test sentence stops whatever its language."""
        rid = self.player.loaded()
        reply = self.store.get(rid) if rid and rid != TEST_REPLY_ID else None
        if rid is None or (reply is not None and reply.lang != e.lang):
            return {"ok": True, "stopped": False}
        snap = self.player.snapshot()
        if self._owner and (s := self._sessions.get(self._owner)):
            s.last = (rid, snap.position_s, False)
        self.player.stop()
        self._owner = None
        return {"ok": True, "stopped": True}

    def _not_downloaded(self, reply: StoredReply | None) -> str | None:
        """Why a reply can't be spoken: its language's model isn't on this Mac."""
        if reply is not None and not self._installed(reply.lang):
            return f"language not downloaded: {reply.lang}"
        return None

    def _start(self, s: _Session, reply_id: str, at: float, play: bool) -> bool:
        reply = self.store.get(reply_id)
        if reply is None or self._not_downloaded(reply):
            return False
        if self._owner and self._owner != s.id:
            self._park()
        if play or s.last is None or s.last[0] != reply.id:
            s.user_paused = False  # a paused reply brought back keeps its rewind
        prepared = prepare(reply.text, fallback=reply.lang)  # keeps the language it was stored with
        self.player.load(reply.id, prepared.sentences, prepared.lang,
                         voice_id=self._speaking_voice(self._session_voices.get(s.id), prepared.lang), at=at)
        self._owner = s.id
        s.last = (reply.id, at, play)
        if play:
            self.player.play()
        return True

    def _park(self) -> None:
        """Pause whatever is playing and remember where its session was."""
        owner = self._sessions.get(self._owner) if self._owner else None
        snap = self.player.snapshot()
        self.player.pause()
        if self._owner != self._focused:
            return  # already parked at its focus-out; keep what was recorded then
        if owner and snap.reply_id:
            owner.last = (snap.reply_id, snap.position_s, snap.playing)

    def _latest_reply(self, s: _Session) -> str | None:
        if s.last:
            return s.last[0]
        for g in self.store.recent():
            if g.session["id"] == s.id and g.replies:
                return g.replies[0].id
        return None

    def _expire_arm(self) -> None:
        if self._armed and self._now >= self._armed.expires:
            self._armed = None


HARNESS_NAMES = {"claude": "Claude", "pi": "Pi", "codex": "Codex", "cursor-agent": "Cursor"}
TERMINAL_NAMES = {"pane": "Pane", "terminal": "Terminal", "cursor": "Cursor", "vscode": "VS Code", "iterm": "iTerm"}
APP_NAMES = {"com.anthropic.claudefordesktop": "Claude desktop", "com.openai.codex": "Codex Desktop"}


def _pick(steps: tuple, current, value, step: int):
    """The new setting: `value` if it is one of `steps`, else `current` moved by `step`
    and clamped to the ends. None for a value off the steps."""
    if value is not None:
        return next((x for x in steps if x == value), None)
    i = steps.index(current) + (step > 0) - (step < 0)
    return steps[min(max(i, 0), len(steps) - 1)]


def label(meta: dict) -> str:
    """`PA · main · Claude · Pane`, `PA · main · Claude · switela` for a remote host, or
    `PA · main · Claude · Claude desktop` for a desktop app."""
    parts = [
        os.path.basename((meta.get("cwd") or "").rstrip("/")) or None,
        meta.get("branch"),
        HARNESS_NAMES.get(meta.get("harness") or "", meta.get("harness")),
        meta.get("remote_host") or TERMINAL_NAMES.get(meta.get("terminal") or "", meta.get("terminal"))
        or APP_NAMES.get(meta.get("app") or "", meta.get("app")),
    ]
    return " · ".join(p for p in parts if p)
