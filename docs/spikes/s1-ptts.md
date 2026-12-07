# S1: ptts on this Mac (2026-11-07)

**Setup:** Apple M4, 16 GB of RAM, macOS 26.4.1, Python 3.12.13, ptts 0.6.0. The script is the spike code (not public).

## English (`phonon-31m-en`, the default model) with Maeve

| | First run (cold, downloads) | Warm run |
|---|---|---|
| Load | 6.7 s | 0.28 s |
| First chunk | 2.5 s | 0.04 s |
| Real-time factor | 0.50 | 0.06 |
| RSS | 384 MB | 275 MB |

`tts.voices` lists only `default`. Even so, `voice="Maeve"` resolves from the catalog (`ptts.catalog_voices()` is module level, not a method), and the audio differs from the default voice. An unknown voice raises `LookupError`.

## German (`hf://gradium/phonon-40m-de`) with Nele
- The model id needs the `hf://` prefix. A bare `gradium/...` raises `LookupError: no checkpoint`.
- It is a gated repo (`GatedRepo`), so it needs `hf auth login` and the terms accepted on huggingface.co. That isn't done yet, so it hasn't been measured.
- `Nele` (de) is in the catalog.

## Consequences for the design
- `synth` loads English at startup and German lazily on the first German reply. If German isn't authorized, it raises `SynthUnavailable` and the reply falls back to English with Maeve.
- Synthesis runs about 16× faster than playback, so per-sentence streaming is enough and no lookahead tuning is needed.
- Validate voices at startup by synthesizing one short phrase, not by checking `tts.voices`.
