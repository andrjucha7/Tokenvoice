# S5: Pocket TTS on the M4

**Question.** How fast is Kyutai Pocket TTS to first audio, cold and warm, on an Apple M4? What is its real-time factor, and how much memory does it use with the five catalog voices (Jane, Anna, Alba, Charles, Michael)? The answer gates D2's latency target (p95 ≤ 1.0 s warm, cold start ≤ 10 s) and whether `synth` preloads voices.

**Answer.** D2 is **confirmed** with a wide margin:
- **Warm:** p95 is under 0.15 s to the first chunk.
- **Cold start, weights cached:** 3.3–4.9 s.
- **Real-time factor:** 0.18–0.30 (median).
- **Memory:** a voice costs almost nothing once its model is loaded. **Preload all five voices of each loaded model.** Load English at start and German on the first German sentence, as in v1, because the second model adds about 450 MB of peak RSS.

Measured 2026-11-08.

## Method

- **Machine:** Apple M4, macOS 26.4, Python 3.12.13, `pocket-tts` 4.0.1. `pocket_tts` sets `torch.set_num_threads(1)`.
- **Script:** the spike code (not public), in a scratch venv.
  - `cold <lang>` runs in a fresh process: it imports, loads the model, conditions Jane and generates the first chunk of a short sentence.
  - `warm` loads both models and the five voices of each. After one warm-up it streams three sentences (short, medium and long) per voice per language, which gives n = 15 per language. It reports time to the first chunk and the real-time factor (synthesis time divided by audio length).
- **Voices:** the predefined embeddings `get_predefined_voice(language, name)`, from `hf://kyutai/pocket-tts-without-voice-cloning/languages/<language>/embeddings/<name>.safetensors`.
- **RSS:** `ru_maxrss`, the peak, not the steady state.
- **Not measured:** time to first audio is the synth's first chunk only. Text prep and the audio device add a little on top; the v1 player measured that at under 50 ms.

## Results

**Cold, from a fresh process.** All times are seconds to the first audio chunk.

| Run | Import | Load | Voice | First chunk | Total | Peak RSS |
|---|---|---|---|---|---|---|
| en, first ever (download) | 3.64 | 7.03 | 1.37 | 0.10 | 12.13 | 1253 MB |
| en, cached ×3 | 3.1–6.6 | 0.64–1.45 | 0.00 | 0.07–0.35 | 3.9–8.4 | 1037 MB |
| de, first ever (download) | 5.93 | 4.19 | 1.56 | 0.06 | 11.73 | 1307 MB |
| de, cached ×3 | 2.6–3.2 | 0.61–0.65 | 0.00 | 0.05–0.06 | 3.3–3.8 | 1037 MB |

Import (torch plus pocket_tts) dominates the cold start. Importing torch alone takes about 1.0 s.

**Warm.** Both models are loaded with five voices each, and everything is cached.

| Language | Median first chunk | p95 | Max | Median RTF | Max RTF |
|---|---|---|---|---|---|
| en | 0.055 s | 0.067 s | 0.077 s | 0.18 | 0.27 |
| de | 0.086 s | 0.149 s | 0.184 s | 0.30 | 0.56 |

An earlier warm run, which also downloaded voices, gave en p95 0.100 s and de p95 0.140 s.

**Memory.**
- English model plus five voices: 1036 MB peak.
- Both models plus ten voice states: 1479–1562 MB peak.
- A cached voice state loads in about 0.00 s and doesn't move the peak.
- An uncached voice takes 1.3–1.7 s to download.

**Determinism.** Seed with `torch.manual_seed` before each sentence. With `generate_audio`, two runs are identical. With `generate_audio_stream` (generation runs in a thread), the length is identical and samples differ by at most 2e-8. Saved positions therefore stay valid on replay, and tests should compare with `allclose` and equal length. A different seed changes the length.

**Four languages (S20, 2026-11-11).**
- Machine: Apple M4, macOS 26.4.1, Python 3.12.13, `pocket-tts` 4.0.1.
- Method: one process runs `PocketSynth` from a models root holding English, German, Spanish and French, all of which pass `Models.verify()`. It speaks one short sentence in Jane's voice per language, in that order. Two figures are read after each sentence:
  - the resident size, from `ps -o rss`;
  - the peak, from `ru_maxrss`.

| Loaded | Load + first sentence | RSS | Peak RSS |
|---|---|---|---|
| en | 6.1 s | 789 MB | 980 MB |
| + de | 3.1 s | 1203 MB | 1364 MB |
| + es | 1.8 s | 1636 MB | 1801 MB |
| + fr | 2.0 s | 2089 MB | 2256 MB |

- Each further language adds about 430 MB of resident memory.
- With all four loaded, the daemon holds about 2.1 GB and peaks at about 2.3 GB.
- A language loads only on its first sentence, and removing it unloads it (`PocketSynth.unload`), so the usual cost is that of the languages actually spoken.

## Findings that change other docs

1. **One model per language, not one multilingual model.** Pocket TTS 4.x has a separate model for each language (`languages/english`, `languages/german`, …). A catalog voice is a per-language embedding of the same speaker, and all five voices exist for both English and German.
   - Download size: two models of 209 MB each; the cache is 968 MB with both languages.
   - `mvp.md` § 1 says "one model download". It is one repo, with one download per language.
   - Consequence for `voices.MODEL`: it becomes a model per language.
2. **The voices-only repo is not gated.** `kyutai/pocket-tts-without-voice-cloning` has `gated=False` and `license=cc-by-4.0`. Only `kyutai/pocket-tts` (with voice cloning) is gated (`auto`).
   - We only need predefined voices, so the app can download directly with no Hugging Face login.
   - This answers the core of **S7**. What remains for S8 is choosing the download host (the HF repo or our own mirror) and how to verify the hash.
3. **The cold start is mostly the import.** The cost of importing torch belongs to the daemon's start, which the app already supervises, so it doesn't show as reply latency. The daemon warms English at start.
