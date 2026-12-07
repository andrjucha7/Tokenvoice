"""Text → float32 mono PCM chunks.

`PocketSynth` speaks the voice catalog (`voices`) through Kyutai Pocket TTS, which has one
model per language. English loads at start with all five voice states. German loads on the
first German sentence, because the second model costs about 450 MB (spike S5). If German
can't load, German text is read by the English model and `status()` says why. A failed load
is tried again after 30 s, or at once after `reset()`.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Iterator, Protocol

import numpy as np

from . import voices

log = logging.getLogger(__name__)

SEED = 0  # seeded per sentence, so a sentence renders the same audio every time


class SynthUnavailable(RuntimeError):
    pass


class Synth(Protocol):
    sample_rate: int

    def stream(self, sentence: str, lang: str, voice_id: str) -> Iterator[np.ndarray]: ...

    def status(self) -> dict: ...


class _Pocket:
    """The real backend. pocket_tts and torch load on first use, never at import.

    It loads only what `models` downloaded and checked: a config naming the local weights and
    tokenizer, and the local voice embeddings. So Pocket TTS never goes to Hugging Face and
    never tries the gated voice-cloning weights (spike S7)."""

    def __init__(self, models=None):
        if models is None:
            from .client import data_dir
            from .models import Models

            models = Models(data_dir() / "models")
        self.models = models

    def _lang(self, language: str) -> str:
        return next(k for k, m in self.models.catalog.items() if m.language == language)

    def load_model(self, language: str):
        from pocket_tts import TTSModel

        return TTSModel.load_model(config=str(self.models.config(self._lang(language))))

    def voice_url(self, language: str, name: str) -> str:
        return str(self.models.embedding(self._lang(language), name))

    def seed(self, n: int) -> None:
        import torch

        torch.manual_seed(n)


class PocketSynth:
    sample_rate = 24000

    RETRY_S = 30.0  # a failed load is tried again after this, e.g. once the download is done

    def __init__(self, backend=None, clock=time.monotonic, models=None):
        """`models` (a `models.Models`) is where the real backend loads from; `backend` is the test seam."""
        self._backend = backend or _Pocket(models)
        self._clock = clock
        self._loaded: dict[str, tuple[object, dict[str, object]]] = {}  # lang -> (model, voice states)
        self._errors: dict[str, tuple[str, float]] = {}  # lang -> (why, when)
        self._load_lock = threading.Lock()
        self._run_lock = threading.Lock()  # one generation at a time; the seed is global

    def warm(self, lang: str) -> None:
        """Load a language now, so its first sentence doesn't wait for it."""
        self._get(lang)

    def reset(self) -> None:
        """Forget load failures, so the next sentence loads at once (the download just finished)."""
        with self._load_lock:
            self._errors.clear()

    def unload(self, lang: str) -> None:
        """Drop a language whose files were just removed, so its memory goes and it reloads
        from disk (or reports itself missing) the next time."""
        with self._load_lock:
            self._loaded.pop(lang, None)
            self._errors.pop(lang, None)

    def status(self) -> dict:
        out = {}
        for lang in voices.MODELS:
            if lang in self._loaded:
                out[lang] = "ready"
            elif lang in self._errors:
                out[lang] = f"unavailable: {self._errors[lang][0]}"
            else:
                out[lang] = "not loaded"
        return out

    def stream(self, sentence: str, lang: str, voice_id: str) -> Iterator[np.ndarray]:
        lang = lang if lang in voices.MODELS else voices.PREVIEW
        model, states = self._get(lang)  # a missing language raises: never read in another accent
        state = states.get(voice_id) or states[voices.default_for(lang).id]
        stop = threading.Event()
        with self._run_lock:
            self._backend.seed(SEED)
            audio = model.generate_audio_stream(state, sentence, copy_state=True, stop=stop)
            try:
                for chunk in audio:
                    yield np.asarray(chunk, dtype=np.float32).reshape(-1)
            finally:
                # Closed early (a cancelled render): Pocket TTS generates on its own thread
                # until `stop` is set. Stop it and drain it before the lock goes, so it can't
                # draw from the global RNG while the next sentence is seeded and generated.
                stop.set()
                for _ in audio:
                    pass

    def _get(self, lang: str):
        # A loaded model is read without the lock, so English keeps speaking while the
        # German model loads (about 12 s on first use, spike S5).
        if (loaded := self._loaded.get(lang)) is not None:
            return loaded
        with self._load_lock:
            if lang in self._loaded:
                return self._loaded[lang]
            if lang in self._errors:
                why, when = self._errors[lang]
                if self._clock() - when < self.RETRY_S:
                    raise SynthUnavailable(why)
                del self._errors[lang]
            language = voices.MODELS[lang].language
            try:
                model = self._backend.load_model(language)
                states = {
                    v.id: model.get_state_for_audio_prompt(self._backend.voice_url(language, v.id))
                    for v in voices.VOICES
                }
                self.sample_rate = int(model.sample_rate)
            except Exception as exc:  # weights not downloaded yet, broken files, ...
                why = f"{type(exc).__name__}: {exc}".splitlines()[0][:300]
                self._errors[lang] = (why, self._clock())
                log.warning("pocket tts %s unavailable: %s", lang, why)
                raise SynthUnavailable(why) from exc
            self._loaded[lang] = (model, states)
            return self._loaded[lang]


class ToneSynth:
    """Test adapter: `ms_per_char` milliseconds of a quiet tone per character,
    delivered in `chunk_ms` chunks. Optionally slow, to test streaming."""

    def __init__(self, sample_rate: int = 1000, ms_per_char: int = 10, chunk_ms: int = 100, delay_s: float = 0.0):
        self.sample_rate = sample_rate
        self.ms_per_char = ms_per_char
        self.chunk = max(1, sample_rate * chunk_ms // 1000)
        self.delay_s = delay_s
        self.calls: list[tuple[str, str, str]] = []

    def status(self) -> dict:
        return dict.fromkeys(voices.MODELS, "ready")

    def stream(self, sentence: str, lang: str, voice_id: str) -> Iterator[np.ndarray]:
        import time

        self.calls.append((sentence, lang, voice_id))
        total = self.sample_rate * self.ms_per_char * len(sentence) // 1000
        for start in range(0, total, self.chunk):
            if self.delay_s:
                time.sleep(self.delay_s)
            yield np.full(min(self.chunk, total - start), 0.1, dtype=np.float32)
