"""One reply's audio on a timeline.

`load()` picks the reply; a background thread synthesizes it sentence by sentence into a
growing buffer while the output plays from the playhead. Rendered replies stay in a small
LRU, so switching back to a session or replaying doesn't synthesize again. A render that
isn't for the loaded reply waits between sentences while the loaded one renders: the synth
runs one sentence at a time, so the reply you are listening to goes first.

Speed is a pitch-preserving time stretch (WSOLA) done while pulling frames. The playhead
stays in speech time, so seeks and positions mean the same at any speed.

The output is a seam: `SoundDeviceOut` plays through CoreAudio, `ManualOut` lets tests
pull frames by hand so time is deterministic.
"""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from dataclasses import dataclass, field

import numpy as np

from .synth import Synth, SynthUnavailable

log = logging.getLogger(__name__)

SENTENCE_GAP_S = 0.18
CACHE_REPLIES = 4
CACHE_MAX_S = 30 * 60
STRETCH_FRAME_S = 0.04  # WSOLA analysis frame
STRETCH_SEEK_S = 0.01  # how far a frame may shift to line up with the last one


class _Render:
    def __init__(self, reply_id: str, sentences: list[str], lang: str, voice_id: str):
        self.reply_id = reply_id
        self.voice_id = voice_id
        self.sentences = sentences
        self.lang = lang
        self.buf = np.zeros(0, dtype=np.float32)
        self.length = 0
        self.starts: list[tuple[int, int]] = []  # (sample offset, sentence index)
        self.done = False
        self.error: str | None = None
        self.cancelled = False

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.reply_id, self.voice_id, self.lang)

    def append(self, chunk: np.ndarray) -> None:
        need = self.length + len(chunk)
        if need > len(self.buf):
            grown = np.zeros(max(need, 2 * len(self.buf), 1 << 16), dtype=np.float32)
            grown[: self.length] = self.buf[: self.length]
            self.buf = grown
        self.buf[self.length : need] = chunk
        self.length = need


@dataclass
class Snapshot:
    reply_id: str | None = None
    playing: bool = False
    position_s: float = 0.0
    buffered_s: float = 0.0
    done: bool = False
    finished: bool = False
    sentence: str | None = None
    error: str | None = None
    extra: dict = field(default_factory=dict)


class Player:
    def __init__(self, synth: Synth, out, volume: float = 1.0, speed: float = 1.0):
        self.synth = synth
        self.out = out
        self.volume = volume
        self.sr = synth.sample_rate
        self._speed = speed
        self._pos = 0
        self._frame = max(4, int(STRETCH_FRAME_S * self.sr) // 2 * 2)
        self._hop = self._frame // 2
        self._tol = max(1, int(STRETCH_SEEK_S * self.sr))
        n = np.arange(self._frame)
        self._win = (0.5 - 0.5 * np.cos(2 * np.pi * n / self._frame)).astype(np.float32)  # sums to 1 at 50%
        self._reset_stretch()
        self._lock = threading.RLock()
        self._turn = threading.Condition(self._lock)  # notified when the loaded render may change
        self._cache: OrderedDict[tuple[str, str, str], _Render] = OrderedDict()  # (reply, voice, lang)
        self._cur: _Render | None = None
        self._playing = False
        self.on_finished = None  # callback(reply_id), called outside the lock
        out.start(self._pull, self.sr)

    # ---------- commands ----------

    def load(self, reply_id: str, sentences: list[str], lang: str, *, voice_id: str,
             at: float = 0.0) -> None:
        """The conductor picks `voice_id` (session, then config); the player never guesses one.
        A reply rendered in another voice or language is a separate render (the test sentence is
        one reply id in every language)."""
        key = (reply_id, voice_id, lang)
        with self._lock:
            r = self._cache.get(key)
            if r is None or r.cancelled:
                r = _Render(reply_id, list(sentences), lang, key[1])
                self._cache[key] = r
                threading.Thread(target=self._render, args=(r,), name=f"synth-{reply_id}", daemon=True).start()
            self._cache.move_to_end(key)
            self._cur = r
            self._pos = max(0, int(at * self.sr))
            self._playing = False
            self._reset_stretch()
            self._evict()
            self._turn.notify_all()

    def loaded(self) -> str | None:
        with self._lock:
            return self._cur.reply_id if self._cur else None

    def play(self) -> None:
        with self._lock:
            if self._cur is not None:
                if self._cur.done and self._pos >= self._cur.length:
                    self._pos = 0  # play after the end starts over
                    self._reset_stretch()
                self._playing = True

    def pause(self) -> None:
        with self._lock:
            self._playing = False

    def seek(self, delta_s: float) -> None:
        with self._lock:
            if self._cur is not None:
                self._pos = min(max(0, self._pos + int(delta_s * self.sr)), self._cur.length)
                self._reset_stretch()

    def restart(self) -> None:
        with self._lock:
            self._pos = 0
            self._reset_stretch()

    @property
    def speed(self) -> float:
        return self._speed

    @speed.setter
    def speed(self, value: float) -> None:
        with self._lock:
            self._speed = float(value)
            self._reset_stretch()

    def stop(self) -> None:
        """Unload. Keeps the render in the cache."""
        with self._lock:
            self._cur = None
            self._pos = 0
            self._playing = False
            self._turn.notify_all()

    def position(self) -> float:
        with self._lock:
            return self._pos / self.sr

    def snapshot(self) -> Snapshot:
        with self._lock:
            r = self._cur
            if r is None:
                return Snapshot()
            sentence = None
            for off, idx in r.starts:
                if off <= self._pos:
                    sentence = r.sentences[idx]
                else:
                    break
            return Snapshot(
                reply_id=r.reply_id,
                playing=self._playing,
                position_s=round(self._pos / self.sr, 2),
                buffered_s=round(r.length / self.sr, 2),
                done=r.done,
                finished=r.done and self._pos >= r.length,
                sentence=sentence,
                error=r.error,
            )

    def timeline(self, step_s: float = 0.04) -> dict | None:
        """The loaded reply as the Listen page draws it: a loudness level (0..1, RMS per
        `step_s` window, scaled to the loud end) and each sentence's start and end, in speech
        seconds. Covers what is rendered so far; `done` says whether that is all of it."""
        with self._lock:
            r = self._cur
            if r is None:
                return None
            audio = r.buf[: r.length].copy()
            starts = list(r.starts)
            done, sentences = r.done, r.sentences
        n = max(1, int(step_s * self.sr))
        count = len(audio) // n
        rms = np.sqrt(np.mean(np.square(audio[: count * n].reshape(count, n)), axis=1)) if count else np.zeros(0)
        loud = float(np.quantile(rms, 0.95)) if count else 0.0
        levels = np.clip(rms / loud, 0, 1) if loud > 0 else rms
        gap = int(self.sr * SENTENCE_GAP_S)
        spans = []
        for i, (off, idx) in enumerate(starts):
            nxt = starts[i + 1][0] if i + 1 < len(starts) else len(audio)
            end = nxt - gap if (i + 1 < len(starts) or done) else nxt
            spans.append({"text": sentences[idx], "start_s": round(off / self.sr, 3),
                          "end_s": round(max(off, end) / self.sr, 3)})
        return {"reply_id": r.reply_id, "step_s": step_s, "levels": [round(float(v), 2) for v in levels],
                "sentences": spans, "done": done, "length_s": round(len(audio) / self.sr, 3)}

    def close(self) -> None:
        with self._lock:
            for r in self._cache.values():
                r.cancelled = True
            self._turn.notify_all()
        self.out.stop()

    # ---------- audio thread ----------

    def _pull(self, frames: int) -> np.ndarray:
        finished = None
        with self._lock:
            out = np.zeros(frames, dtype=np.float32)
            r = self._cur
            if self._playing and r is not None:
                if self._speed == 1.0:
                    n = max(0, min(frames, r.length - self._pos))
                    if n:
                        out[:n] = r.buf[self._pos : self._pos + n]
                        self._pos += n
                else:
                    self._stretch_into(r, out)
                out *= self.volume
                if r.done and self._pos >= r.length:
                    self._playing = False
                    self._reset_stretch()
                    finished = r.reply_id
        if finished and self.on_finished:
            self.on_finished(finished)
        return out

    # ---------- time stretch (WSOLA) ----------

    def _reset_stretch(self) -> None:
        self._ready = np.zeros(0, dtype=np.float32)  # stretched samples not yet played
        self._tail = np.zeros(self._hop, dtype=np.float32)  # overlap carried to the next hop
        self._src = float(self._pos)  # exact playhead, in speech time
        self._last: int | None = None  # where the previous frame was taken from

    def _stretch_into(self, r: _Render, out: np.ndarray) -> None:
        if abs(self._src - self._pos) >= 1:  # someone moved the playhead
            self._reset_stretch()
        filled = 0
        while filled < len(out):
            if not len(self._ready) and not self._stretch_hop(r):
                break  # waiting for synthesis, or at the end
            n = min(len(out) - filled, len(self._ready))
            out[filled : filled + n] = self._ready[:n]
            self._ready = self._ready[n:]
            filled += n

    def _stretch_hop(self, r: _Render) -> bool:
        """Produce one hop of stretched audio. False when there is nothing to produce."""
        N, H, tol = self._frame, self._hop, self._tol
        nominal = int(self._src)
        if nominal >= r.length:
            self._pos = r.length
            return False
        if not r.done and nominal + N + tol > r.length:
            return False  # underrun: wait for more audio
        src = r.buf[: r.length]

        def frame(at: int) -> np.ndarray:
            seg = src[max(0, at) : at + N]
            if len(seg) < N:
                seg = np.concatenate([seg, np.zeros(N - len(seg), dtype=np.float32)])
            return seg

        start = nominal
        if self._last is not None:
            # Pick the frame near `nominal` that best continues the previous one.
            template = frame(self._last + H)
            lo = max(0, nominal - tol)
            region = src[lo : nominal + tol + N]
            if len(region) >= N + 1:
                corr = np.correlate(region, template, mode="valid")
                start = lo + int(np.argmax(corr))
        grain = frame(start) * self._win
        grain[:H] += self._tail
        self._ready = grain[:H].copy()
        self._tail = grain[H:].copy()
        self._last = start
        self._src += H * self._speed
        self._pos = min(int(self._src), r.length)
        return True

    # ---------- synthesis thread ----------

    def _render(self, r: _Render) -> None:
        gap = np.zeros(int(self.sr * SENTENCE_GAP_S), dtype=np.float32)
        try:
            for idx, sentence in enumerate(r.sentences):
                with self._lock:
                    while not r.cancelled and self._cur not in (None, r) and not self._cur.done:
                        self._turn.wait()  # the loaded reply goes first
                    if r.cancelled:
                        return
                    r.starts.append((r.length, idx))
                try:
                    for chunk in self.synth.stream(sentence, r.lang, r.voice_id):
                        with self._lock:
                            if r.cancelled:
                                return
                            r.append(chunk)
                except SynthUnavailable:
                    raise
                except Exception as exc:  # one bad sentence: log and skip it
                    log.warning("synthesis failed for %r: %s", sentence[:40], exc)
                with self._lock:
                    r.append(gap)
        except SynthUnavailable as exc:
            with self._lock:
                r.error = str(exc)
        finally:
            with self._lock:
                r.done = True
                if r.error or r.cancelled:
                    # Don't keep a broken render around; the next load retries.
                    if self._cache.get(r.key) is r and r is not self._cur:
                        self._cache.pop(r.key)
                    r.cancelled = True
                self._turn.notify_all()

    def _evict(self) -> None:
        def total() -> int:
            return sum(x.length for x in self._cache.values())

        while len(self._cache) > CACHE_REPLIES or (len(self._cache) > 1 and total() > CACHE_MAX_S * self.sr):
            key, r = next(iter(self._cache.items()))
            if r is self._cur:
                self._cache.move_to_end(key)
                if len(self._cache) == 1:
                    break
                continue
            r.cancelled = True
            self._cache.pop(key)


class ManualOut:
    """Test output: call `pull(frames)` to advance time."""

    def __init__(self):
        self._pull = None
        self.sr = None
        self.stopped = False

    def start(self, pull, sr: int) -> None:
        self._pull, self.sr = pull, sr

    def pull(self, frames: int) -> np.ndarray:
        return self._pull(frames)

    def advance(self, seconds: float) -> np.ndarray:
        return self._pull(int(seconds * self.sr))

    def stop(self) -> None:
        self.stopped = True


class SoundDeviceOut:
    def __init__(self):
        self._stream = None

    def start(self, pull, sr: int) -> None:
        import sounddevice as sd

        def callback(outdata, frames, _time, _status):
            outdata[:, 0] = pull(frames)

        self._stream = sd.OutputStream(samplerate=sr, channels=1, dtype="float32", callback=callback)
        self._stream.start()

    def stop(self) -> None:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
