"""The voice model download: every file `voices.MODELS` pins, from Hugging Face (spike S7).

Each file is fetched from its `resolve/<commit>` URL into `<file>.part`, resumed with
`Range` after a break, and checked against its pinned size and sha256 before it is moved
into place, so a file at its final path has always been checked. A bad file is fetched once
more; a second bad one raises `DownloadFailed`.

`config(lang)` writes a Pocket TTS config whose weights and tokenizer are these local files,
so Pocket TTS never goes online and never tries the gated voice-cloning repo.
"""

from __future__ import annotations

import hashlib
import logging
import shutil
import threading
import urllib.request
from pathlib import Path
from typing import Callable, Protocol

from . import voices

log = logging.getLogger(__name__)

Progress = Callable[[int, int], None]  # (done bytes, total bytes)
CHUNK = 1 << 20


class DownloadFailed(RuntimeError):
    pass


class Fetcher(Protocol):
    def get(self, url: str, dest: Path, offset: int, on_bytes: Callable[[int], None] | None = None) -> int:
        """Fetch `url` into `dest`: from `offset` on, appended, when the server answers 206;
        the whole file, replacing `dest`, when it answers 200. Returns the status."""
        ...


class HttpFetcher:
    USER_AGENT = "TokenVoice"

    def __init__(self, timeout: float = 60.0):
        self.timeout = timeout

    def get(self, url, dest, offset, on_bytes=None):
        headers = {"User-Agent": self.USER_AGENT}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        req = urllib.request.Request(url, headers=headers)  # urllib follows the CDN redirect, Range kept
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            status = r.status
            with open(dest, "ab" if status == 206 else "wb") as f:
                while chunk := r.read(CHUNK):
                    f.write(chunk)
                    if on_bytes:
                        on_bytes(len(chunk))
        return status


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except FileNotFoundError:
        return 0


class Models:
    def __init__(self, root: Path, fetcher: Fetcher | None = None, catalog: dict[str, voices.Model] | None = None):
        self.root = Path(root)
        self.fetcher = fetcher or HttpFetcher()
        self.catalog = catalog if catalog is not None else voices.MODELS

    def _dir(self, lang: str) -> Path:
        return self.root / self.catalog[lang].language

    def _path(self, model: voices.Model, f: voices.File) -> Path:
        return self.root / model.language / f.path

    def _files(self, lang: str | None = None):
        """(file, its local path) for one language, or every language."""
        for x in (self.catalog if lang is None else [lang]):
            m = self.catalog[x]
            yield from ((f, self._path(m, f)) for f in m.files)

    def total_bytes(self, langs=None) -> int:
        return sum(f.size for lang in (langs or self.catalog) for f in self.catalog[lang].files)

    def downloaded_bytes(self, lang: str | None = None) -> int:
        """Bytes already on disk: complete files plus what each `.part` kept."""
        def have(f, p):
            n = _size(p)
            return n if n == f.size else min(f.size, _size(p.with_name(p.name + ".part")))
        return sum(have(f, p) for f, p in self._files(lang))

    def present(self, lang: str | None = None) -> bool:
        """Every file is in place with its pinned size. The hash was checked when it arrived."""
        return all(_size(p) == f.size and p.is_file() for f, p in self._files(lang))

    def begin(self, lang: str) -> None:
        """Mark a language as chosen before any of its files come."""
        self._dir(lang).mkdir(parents=True, exist_ok=True)

    def started(self, lang: str) -> bool:
        """Some of the language is on disk: a download began and wasn't removed since."""
        return self._dir(lang).is_dir()

    def remove(self, lang: str) -> None:
        """Delete one language's files, and nothing else. Raises OSError when some stay."""
        d = self._dir(lang)
        if d.exists():
            shutil.rmtree(d)

    def verify(self, lang: str | None = None) -> bool:
        """Like `present`, but hashes every file (about 1 s for a model)."""
        return self.present(lang) and all(_sha256(p) == f.sha256 for f, p in self._files(lang))

    def ensure(self, progress: Progress | None = None, langs=None) -> Path:
        """Fetch whatever is missing, in catalog order. Raises DownloadFailed."""
        langs = list(langs or self.catalog)
        total = self.total_bytes(langs)
        base = 0  # bytes of the files before this one

        for lang in langs:
            model = self.catalog[lang]
            for f in model.files:
                got = 0  # this file's bytes, capped so a restart from zero never runs the count past it

                def at(n: int, f=f) -> None:
                    nonlocal got
                    got = min(f.size, n)
                    if progress:
                        progress(base + got, total)

                self._fetch(model, f, lambda n: at(got + n), at)
                base += f.size
                if progress:
                    progress(base, total)
        return self.root

    def _fetch(self, model: voices.Model, f: voices.File, on_bytes, at) -> None:
        """`on_bytes(n)` counts bytes as they arrive; `at(n)` sets the count, to the `.part`
        size before each try, so a resumed file counts what it already has."""
        final = self._path(model, f)
        if _size(final) == f.size:
            return
        final.parent.mkdir(parents=True, exist_ok=True)
        part = final.with_name(final.name + ".part")
        url = model.url(f)
        for attempt in (1, 2):
            offset = _size(part)
            if offset > f.size:
                part.unlink()
                offset = 0
            if offset < f.size:
                at(offset)
                try:
                    self.fetcher.get(url, part, offset, on_bytes)
                except OSError as exc:  # the .part stays for the next try to resume
                    raise DownloadFailed(f"{model.language}/{f.path}: {exc}") from exc
            if _size(part) == f.size and _sha256(part) == f.sha256:
                part.replace(final)
                return
            log.warning("%s/%s doesn't match its pinned hash (try %d)", model.language, f.path, attempt)
            part.unlink(missing_ok=True)
        raise DownloadFailed(f"{model.language}/{f.path} doesn't match its pinned hash")

    # ---------- what Pocket TTS loads ----------

    def embedding(self, lang: str, voice_id: str) -> Path:
        return self.root / self.catalog[lang].language / "embeddings" / f"{voices.get(voice_id).id}.safetensors"

    def config(self, lang: str) -> Path:
        """A Pocket TTS config for `lang` naming only the local weights and tokenizer."""
        if not self.present(lang):
            raise DownloadFailed(f"the {self.catalog[lang].language} model isn't downloaded")
        import importlib.util

        import yaml  # a Pocket TTS dependency

        language = self.catalog[lang].language
        spec = importlib.util.find_spec("pocket_tts")  # finds the package without importing torch
        base = Path(spec.origin).parent / "config" / f"{language}.yaml"
        cfg = yaml.safe_load(base.read_text())
        d = self.root / language
        cfg["weights_path"] = str(d / "model.safetensors")
        cfg.pop("weights_path_without_voice_cloning", None)
        cfg["flow_lm"]["lookup_table"]["tokenizer_path"] = str(d / "tokenizer.json")
        out = d / "pocket.yaml"
        text = yaml.safe_dump(cfg)
        if not out.exists() or out.read_text() != text:
            tmp = out.with_name(out.name + ".tmp")
            tmp.write_text(text)
            tmp.replace(out)
        return out


class Downloader:
    """The daemon's background downloads, one language at a time, and what `/state` shows.

    Each language has its own state: missing, downloading (or waiting its turn), present or
    failed. The top-level fields sum up the required languages and every language that isn't
    missing; the required ones decide the state unless one of them downloads."""

    def __init__(self, models: Models, on_done: Callable[[str], None] | None = None,
                 on_removed: Callable[[str], None] | None = None):
        self.models = models
        self.on_done = on_done
        self.on_removed = on_removed
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._busy = False  # a worker is taking languages off the queue
        self._queue: list[str] = []
        self._total = {x: models.total_bytes([x]) for x in models.catalog}
        self._langs = {x: self._fresh(x) for x in models.catalog}

    def _present(self, lang: str) -> dict:
        return {"state": "present", "done": self._total[lang], "error": None}

    def _fresh(self, lang: str) -> dict:
        """What is on disk: present, or missing with the bytes kept so far."""
        if self.models.present(lang):
            return self._present(lang)
        return {"state": "missing", "done": self.models.downloaded_bytes(lang), "error": None}

    def phase(self, lang: str) -> str:
        """One language's state: missing, downloading, present or failed."""
        with self._lock:
            return self._langs[lang]["state"]

    def state(self) -> dict:
        with self._lock:
            langs = {x: {"state": v["state"], "done_bytes": v["done"],
                         "total_bytes": self._total[x], "error": v["error"]} for x, v in self._langs.items()}
        counted = [v for x, v in langs.items() if self._required(x) or v["state"] != "missing"]
        # The required languages decide; an optional one that failed shows in `languages` only.
        required = [v for x, v in langs.items() if self._required(x)]
        overall = ("downloading" if any(v["state"] == "downloading" for v in counted)
                   else next((s for s in ("failed", "missing") if any(v["state"] == s for v in required)), "present"))
        error = next((v["error"] for v in required if v["error"]), None)
        # Ready: every required language is here, so speech works; optional ones may still come.
        return {"state": overall, "ready": all(v["state"] == "present" for v in required),
                "done_bytes": sum(v["done_bytes"] for v in counted),
                "total_bytes": sum(v["total_bytes"] for v in counted), "error": error,
                "languages": langs}

    def start(self, langs=None) -> bool:
        """Queue (or retry) the languages that aren't in place, and the required ones with them;
        False when none needed queueing. Without `langs`: what `wanted()` names, so a bare retry
        retries what failed."""
        asked = self.wanted() if langs is None else [x for x in self.models.catalog if self._required(x)] + list(langs)
        langs = [x for x in dict.fromkeys(asked) if x in self.models.catalog]
        with self._lock:
            added = False
            for x in langs:
                if self._langs[x]["state"] == "downloading":
                    continue
                fresh = self._fresh(x)
                if fresh["state"] == "present":
                    self._langs[x] = fresh
                    continue
                self.models.begin(x)  # chosen: a later launch resumes it, even if none of it came
                self._langs[x] = {**fresh, "state": "downloading"}
                self._queue.append(x)
                added = True
            if added and not self._busy:  # not is_alive(): a finished worker may still be ending
                self._busy = True
                self._thread = threading.Thread(target=self._run, name="models", daemon=True)
                self._thread.start()
            return added

    def _required(self, lang: str) -> bool:
        return self.models.catalog[lang].required

    def wanted(self) -> list[str]:
        """The required languages, plus every language that was chosen (its download began), so
        a removed language stays removed."""
        return [x for x in self.models.catalog if self._required(x) or self.models.started(x)]

    def resume(self) -> bool:
        """At startup: finish what `wanted()` names. A fresh install waits for the onboarding
        to choose its languages."""
        if not any(self.models.started(x) for x in self.models.catalog):
            return False
        return self.start()

    def remove(self, lang: str) -> None:
        """Delete a language's files. A required language stays, and a running download can't be removed."""
        if lang not in self.models.catalog:
            raise KeyError(lang)
        with self._lock:
            if self._required(lang):
                raise ValueError(f"{self.models.catalog[lang].name} can't be removed")
            if self._langs[lang]["state"] == "downloading":
                raise ValueError(f"{lang} is downloading")
            try:
                self.models.remove(lang)
            except OSError as exc:
                self._langs[lang] = self._fresh(lang)  # what is left on disk
                raise ValueError(f"couldn't delete every {lang} file: {exc}") from exc
            self._langs[lang] = {"state": "missing", "done": 0, "error": None}
        log.info("removed the %s voice model", self.models.catalog[lang].language)
        if self.on_removed:
            self.on_removed(lang)

    def join(self, timeout: float | None = None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def _progress(self, lang: str, done: int, total: int) -> None:
        with self._lock:
            self._langs[lang]["done"] = done

    def _run(self) -> None:
        while True:
            with self._lock:
                if not self._queue:
                    self._busy = False
                    return
                lang = self._queue.pop(0)
            try:
                self.models.ensure(lambda d, t: self._progress(lang, d, t), langs=[lang])
            except Exception as exc:  # DownloadFailed, or anything else: show it, keep the daemon up
                log.warning("%s model download failed: %s", lang, exc)
                with self._lock:
                    self._langs[lang].update(state="failed", error=str(exc)[:300])
                continue
            with self._lock:
                self._langs[lang] = self._present(lang)
            log.info("the %s voice model is downloaded", self.models.catalog[lang].language)
            if self.on_done:
                try:
                    self.on_done(lang)
                except Exception:  # a failed warm-up mustn't strand the languages still queued
                    log.exception("after the %s download", lang)
