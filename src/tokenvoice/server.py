"""HTTP transport for the conductor.

Binds 127.0.0.1 only. Every route needs `Authorization: Bearer <token>`; the token sits in
a 0600 file, so a web page in a browser can't drive the daemon.
"""

from __future__ import annotations

import hmac
import json
import logging
import re
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import voices
from .conductor import (AppFocus, Command, Conductor, Dismiss, Focus, LanguageRemoved, Mute, Open, Prompt,
                        Reply, Revoke, SessionEnded, SessionStarted, SetVoice, Show, SpeakTest, Speed, Undo, Voice,
                        Volume)

log = logging.getLogger(__name__)

MAX_BODY = 2_000_000
HOST = "127.0.0.1"

# A remote host may only do this much.
HOST_MAX_BODY = 256_000
HOST_MAX_REPLY = 50_000  # bytes of reply text
HOST_RATE = 10  # replies ...
HOST_WINDOW_S = 60.0  # ... per this many seconds, per host
HOST_META = ("cwd", "branch", "harness")  # all a host may say about a session; jump targets come from the Mac

_SESSION = re.compile(r"^/session/([^/]+)(?:/(focus|prompt|reply|dismiss|revoke|undo|show|voice))?$")
# The panel's hover controls (S3), and the Sessions section's "Show in panel" (S17).
_PANEL_EVENTS = {"dismiss": Dismiss, "revoke": Revoke, "undo": Undo, "show": Show}


def _turn_post(method: str, path: str) -> tuple[str, str] | None:
    """(sid, "prompt" | "reply") for a POST of a turn, the requests the adapters send."""
    m = _SESSION.match(path)
    if method != "POST" or not m or m.group(2) not in ("prompt", "reply"):
        return None
    return m.group(1), m.group(2)


_ADAPTER = re.compile(r"^([a-z][a-z0-9-]{0,31})/([0-9]{1,6})$")  # X-TokenVoice-Adapter: hook/2

# The adapter version each one ships (D5). Raise it with the adapter's own VERSION.
CURRENT_ADAPTERS = {"hook": 4, "pi": 2}
HARNESS_ADAPTER = {"claude": "hook", "codex": "hook", "pi": "pi"}  # who sent a request without the header
_OPEN = re.compile(r"^/open/([A-Za-z0-9]+)$")


class HttpError(Exception):
    def __init__(self, code: int, message: str, extra: dict | None = None):
        super().__init__(message)
        self.code = code
        self.extra = extra or {}  # more fields for the error body


class AdapterVersions:
    """The last adapter version seen per harness and host, in memory, for `/state` (D5, D6).

    Every version is accepted; an older one, or none, only marks the harness "update needed".
    Keyed by harness, not adapter, because the old Claude hook and the new Codex one are both
    "hook": one entry would flip between them. Keyed by host too (`local`, or the host whose
    credential sent it), so an old hook on a VPS doesn't hide the Mac's current one."""

    def __init__(self):
        self._lock = threading.Lock()
        self._seen: dict[tuple[str, str], tuple[str, int]] = {}

    def saw(self, header: str | None, harness: str | None, host: str = "local") -> None:
        m = _ADAPTER.match(header or "")
        name, version = (m.group(1), int(m.group(2))) if m else (HARNESS_ADAPTER.get(harness or ""), 1)
        if name is None:
            return
        with self._lock:
            self._seen[(harness or name, host)] = (name, version)

    def state(self) -> list[dict]:
        with self._lock:
            seen = sorted(self._seen.items(), key=lambda kv: (kv[0][0], kv[0][1] != "local", kv[0][1]))
        return [{"harness": h, "adapter": name, "version": v, "update_needed": v < CURRENT_ADAPTERS.get(name, 0),
                 "host": host}
                for (h, host), (name, v) in seen]


class Unwrapped:
    """The last Claude Code or Codex session that ran outside `tokenvoice run`, and why (S27).

    In memory: the hook reports one on each prompt, and a wrapped session of that harness clears it.
    The cause is worked out on each read, from the aliases as they are then, so an install from the
    command line or a hand edit of the rc file changes it too. The panel turns the cause into its hint."""

    HARNESSES = ("claude", "codex")
    PLACES = ("terminal", "ide")

    def __init__(self):
        self._lock = threading.Lock()
        self._last: dict | None = None

    def saw(self, harness: str, where: str, now: float) -> None:
        with self._lock:
            self._last = {"harness": harness, "where": where, "at": now}

    def clear(self, harness: str) -> None:
        with self._lock:
            if self._last is not None and self._last["harness"] == harness:
                self._last = None

    def state(self, ig) -> dict | None:
        with self._lock:
            last = dict(self._last) if self._last else None
        if last is None:
            return None
        state, rc = ig.aliases()  # file reads, outside the lock
        cause = "ide" if last["where"] == "ide" else {  # an editor extension: no alias reaches it
            "missing": "no-aliases", "installed": "old-window"}.get(state, "aliases-outdated")
        return last | {"cause": cause, "rc": ig.shown(rc)}


def route(conductor: Conductor, method: str, path: str, body: dict, now: float, hosts=None, adapters=None,
          downloader=None, integrations=None, unwrapped=None) -> dict:
    """Turns one request into one conductor call. Raises HttpError."""
    if method == "GET" and path == "/state":
        state = conductor.state()
        state["hosts"] = hosts.names() if hosts is not None else []
        state["adapters"] = adapters.state() if adapters is not None else []
        state["models"] = downloader.state() if downloader is not None else None
        state["unwrapped"] = unwrapped.state(integrations) if unwrapped is not None and integrations is not None else None
        return state
    if path == "/unwrapped" and integrations is not None and unwrapped is not None:
        if method != "POST":
            raise HttpError(405, "method not allowed")
        harness, where = body.get("harness"), body.get("where")
        if harness not in Unwrapped.HARNESSES or where not in Unwrapped.PLACES:
            raise HttpError(400, "harness must be claude or codex, where terminal or ide")
        unwrapped.saw(harness, where, now)
        return {"ok": True}
    if path == "/models/download" and downloader is not None:
        if method != "POST":
            raise HttpError(405, "method not allowed")
        langs = body.get("langs")
        if langs is not None and not (isinstance(langs, list)
                                      and all(isinstance(x, str) and x in downloader.models.catalog for x in langs)):
            raise HttpError(400, "langs must list languages TokenVoice speaks")
        started = downloader.start(langs)
        return {"started": started, "models": downloader.state()}
    if path == "/models/remove" and downloader is not None:
        if method != "POST":
            raise HttpError(405, "method not allowed")
        lang = body.get("lang")
        if not (isinstance(lang, str) and lang in downloader.models.catalog):
            raise HttpError(400, "lang must be a language TokenVoice speaks")
        try:
            downloader.remove(lang)
        except ValueError as exc:
            raise HttpError(409, str(exc)) from exc
        conductor.handle(LanguageRemoved(lang), now)  # a reply playing in it stops (S24)
        return {"ok": True, "models": downloader.state()}
    if path == "/speak/test":  # onboarding's "Play a test sentence" (S8b)
        if method == "GET":  # its levels and sentence times, for the Listen page
            timeline = conductor.test_timeline()
            if timeline is None:
                raise HttpError(404, "the test sentence isn't loaded")
            return timeline
        if method != "POST":
            raise HttpError(405, "method not allowed")
        lang, voice = body.get("lang"), body.get("voice")
        if lang is not None and not (isinstance(lang, str) and lang in voices.MODELS):
            raise HttpError(400, "lang must be a language TokenVoice speaks")
        if voice is not None and not (isinstance(voice, str) and voice in voices.IDS):
            raise HttpError(400, "voice must be a TokenVoice voice")
        if downloader is not None:
            want = lang or voices.PREVIEW
            if want not in downloader.models.catalog or downloader.phase(want) != "present":
                raise HttpError(409, "the voices aren't downloaded yet" if lang is None
                                else f"{voices.MODELS[want].name} isn't downloaded yet")
        return conductor.handle(SpeakTest(lang, voice), now)
    if path.startswith("/integrations") and integrations is not None:
        return _integrations(integrations, method, path, body)
    if method == "GET" and path == "/health":
        return {"ok": True}
    if method == "POST" and path == "/session":
        sid = _need(body, "id")
        meta = {k: v for k, v in body.items() if k != "id"}
        if unwrapped is not None and isinstance(meta.get("harness"), str):  # it runs wrapped now
            unwrapped.clear(meta["harness"])
        return conductor.handle(SessionStarted(sid, meta), now)
    if method == "POST" and path == "/command":
        try:
            return conductor.handle(Command(_need(body, "action")), now)
        except ValueError as exc:
            raise HttpError(400, str(exc)) from exc
    if path in ("/voice", "/mute"):
        if method != "POST":
            raise HttpError(405, "method not allowed")
        if path == "/voice":
            return conductor.handle(Voice(_optional_bool(body, "on")), now)
        sid = body.get("session")
        if sid is not None and (not isinstance(sid, str) or not sid):
            raise HttpError(400, "session must be a string")
        return conductor.handle(Mute(sid, _optional_bool(body, "muted")), now)
    if path in ("/speed", "/volume"):
        if method != "POST":
            raise HttpError(405, "method not allowed")
        value, step = body.get("value"), body.get("step", 0)
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))):
            raise HttpError(400, "value must be a number")
        if step not in (-1, 0, 1) or isinstance(step, bool):
            raise HttpError(400, "step must be 1 or -1")
        if value is None and step == 0:
            raise HttpError(400, "give a value or a step")
        event = Speed(value, step) if path == "/speed" else Volume(value, step)
        res = conductor.handle(event, now)
        if res.get("ok") is False:
            raise HttpError(400, res["reason"])
        return res
    if path == "/focus/app":  # FrontmostWatcher: an app came to the front (S6)
        if method != "POST":
            raise HttpError(405, "method not allowed")
        return conductor.handle(AppFocus(_need(body, "bundle_id")), now)
    if m := _OPEN.match(path):
        if method != "POST":
            raise HttpError(405, "method not allowed")
        return conductor.handle(Open(m.group(1)), now)
    if m := _SESSION.match(path):
        sid, sub = m.group(1), m.group(2)
        if sub is None and method == "DELETE":
            return conductor.handle(SessionEnded(sid), now)
        if method != "POST" or sub is None:
            raise HttpError(405, "method not allowed")
        if sub == "focus":
            return conductor.handle(Focus(sid, bool(body.get("focused")), body.get("meta")), now)
        if sub == "prompt":  # a desktop hook's meta registers a session no wrapper opened
            meta = body.get("meta")
            return conductor.handle(Prompt(sid, meta if isinstance(meta, dict) else None), now)
        if sub == "voice":
            voice_id = body.get("voice_id", "")
            if voice_id is not None and not (isinstance(voice_id, str) and voice_id in voices.IDS):
                raise HttpError(400, "voice_id must be a TokenVoice voice or null")
            return conductor.handle(SetVoice(sid, voice_id), now)
        if sub == "reply":
            text = body.get("text")
            if not isinstance(text, str):
                raise HttpError(400, "text must be a string")
            return conductor.handle(Reply(sid, text, body.get("meta")), now)
        return conductor.handle(_PANEL_EVENTS[sub](sid), now)
    raise HttpError(404, "not found")


_INTEGRATIONS = threading.Lock()  # one install or uninstall at a time


def _report_json(report, home) -> dict:
    from .integrations import display

    # `rc`: the shell file the alias block went into, for the Done page's `source` line (S26).
    return {"changed": [{"what": what, "file": str(p)} for what, p in report.changed],
            "skipped": [{"file": str(p), "why": why} for p, why in report.skipped],
            "rc": display(report.rc, home) if report.rc else None}


def _integrations(ig, method: str, path: str, body: dict) -> dict:
    """The Integrations section's routes (D17): what `tokenvoice install --only` / `uninstall` do."""
    if path == "/integrations":
        if method != "GET":
            raise HttpError(405, "method not allowed")
        return {"items": [s.to_json() for s in ig.status()]}
    if path not in ("/integrations/install", "/integrations/uninstall"):
        raise HttpError(404, "not found")
    if method != "POST":
        raise HttpError(405, "method not allowed")
    items = body.get("items")
    # "Uninstall all…" sends no `items` at all; an empty or null one is a client bug, not "everything"
    everything = path.endswith("/uninstall") and "items" not in body
    if not everything and (not isinstance(items, list) or not items or not all(isinstance(i, str) for i in items)):
        raise HttpError(400, "items must be a list of item names")
    from .integrations import IntegrationError

    with _INTEGRATIONS:
        try:
            report = ig.install(items) if path.endswith("/install") else ig.uninstall(None if everything else items)
        except ValueError as exc:
            raise HttpError(400, str(exc)) from exc
        except IntegrationError as exc:
            raise HttpError(409, str(exc)) from exc
        return {**_report_json(report, ig.home), "items": [s.to_json() for s in ig.status()]}


class HostGate:
    """What a remote host's token may do: post a prompt or a reply for a session the Mac
    wrapper opened for that host, with filtered meta, within a reply rate limit."""

    def __init__(self):
        self._lock = threading.Lock()
        self._recent: dict[str, deque] = {}

    def route(self, conductor: Conductor, host: str, method: str, path: str, body: dict, now: float) -> dict:
        if (turn := _turn_post(method, path)) is None:
            raise HttpError(403, "not allowed for a remote host")
        sid, sub = turn
        meta = conductor.session_meta(sid)
        if meta is None or meta.get("remote_host") != host:
            raise HttpError(403, "not this host's session")
        if sub == "prompt":
            return conductor.handle(Prompt(sid), now)
        text = body.get("text")
        if not isinstance(text, str):
            raise HttpError(400, "text must be a string")
        if len(text.encode()) > HOST_MAX_REPLY:
            raise HttpError(413, "reply too large")
        self._take(host, now)
        raw = body.get("meta") if isinstance(body.get("meta"), dict) else {}
        clean = {k: raw[k][:500] for k in HOST_META if isinstance(raw.get(k), str) and raw[k]}
        return conductor.handle(Reply(sid, text, clean or None), now)

    def _take(self, host: str, now: float) -> None:
        with self._lock:
            q = self._recent.setdefault(host, deque())
            while q and q[0] <= now - HOST_WINDOW_S:
                q.popleft()
            if len(q) >= HOST_RATE:
                raise HttpError(429, "too many replies")
            q.append(now)


def _need(body: dict, key: str) -> str:
    v = body.get(key)
    if not isinstance(v, str) or not v:
        raise HttpError(400, f"{key} is required")
    return v


def _optional_bool(body: dict, key: str) -> bool | None:
    v = body.get(key)
    if v is not None and not isinstance(v, bool):
        raise HttpError(400, f"{key} must be true or false")
    return v


def make_server(conductor: Conductor, token: str, port: int, hosts=None, clock=time.time,
                downloader=None, integrations=None) -> ThreadingHTTPServer:
    """`hosts` (a `Hosts` registry) lets registered remote hosts in with their own, narrower token.
    `downloader` (`models.Downloader`) and `integrations` (`integrations.Integrations`) add their
    routes; a host token never reaches them."""
    expected = f"Bearer {token}".encode()
    gate = HostGate()
    adapters = AdapterVersions()
    unwrapped = Unwrapped()

    class Handler(BaseHTTPRequestHandler):
        server_version = "tokenvoiced"

        def log_message(self, fmt, *args):
            log.debug(fmt, *args)

        def _handle(self):
            try:
                given = self.headers.get("Authorization") or ""
                host = None
                if not hmac.compare_digest(given.encode(), expected):
                    if hosts is not None and given.startswith("Bearer "):
                        host = hosts.match_token(given[len("Bearer "):])
                    if host is None:
                        raise HttpError(401, "bad token")
                length = int(self.headers.get("Content-Length") or 0)
                if length > (HOST_MAX_BODY if host else MAX_BODY):
                    raise HttpError(413, "body too large")
                raw = self.rfile.read(length) if length else b""
                try:
                    body = json.loads(raw) if raw else {}
                except ValueError as exc:
                    raise HttpError(400, "invalid json") from exc
                if not isinstance(body, dict):
                    raise HttpError(400, "body must be an object")
                path = self.path.split("?", 1)[0]
                if host:
                    res = gate.route(conductor, host, self.command, path, body, clock())
                else:
                    res = route(conductor, self.command, path, body, clock(), hosts, adapters, downloader, integrations,
                                unwrapped=unwrapped)
                self._note_adapter(path, host)
                self._send(200, res)
            except HttpError as exc:
                self._send(exc.code, {"error": str(exc), **exc.extra})
            except Exception as exc:  # never let one request kill the daemon
                log.exception("request failed")
                self._send(500, {"error": type(exc).__name__})

        def _note_adapter(self, path: str, host: str | None):
            """Prompt and reply posts come from the adapters; note which version sent them."""
            if (turn := _turn_post(self.command, path)) is None:
                return
            meta = conductor.session_meta(turn[0])
            if meta is not None:
                adapters.saw(self.headers.get("X-TokenVoice-Adapter"), meta.get("harness"), host or "local")

        def _send(self, code: int, payload: dict):
            data = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = do_DELETE = _handle

    httpd = ThreadingHTTPServer((HOST, port), Handler)
    httpd.daemon_threads = True
    httpd.conductor = conductor
    return httpd
