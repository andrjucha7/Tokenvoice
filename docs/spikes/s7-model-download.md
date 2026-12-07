# Spike S7: where the voice models download from, and how a download is checked

Gates `models` (slice S8). Opened 2026-11-08. Time box: 1 hour.

## Question

S5 showed that `kyutai/pocket-tts-without-voice-cloning` is ungated (CC BY 4.0). Still open (`code-design.md` § Unknowns):
1. Does the app download straight from Hugging Face, or from a mirror of our own?
2. How does it check a downloaded file, and can a broken download resume?

## Decision rule (written before measuring)

The app downloads straight from `huggingface.co/<repo>/resolve/<commit>/<file>`, pinned to a commit, if all four hold for every file it needs:
1. **No login:** a request with no `Authorization` header gets the file.
2. **Hash known up front:** Hugging Face states the file's sha256 at that commit (`X-Linked-Etag` or the tree API's `lfs.oid`), and it equals the sha256 of the downloaded bytes in 3 of 3 downloads.
3. **Resume:** a `Range: bytes=N-` request returns 206 and the bytes from offset N, identical to the full file's tail.
4. **Speed:** the median throughput over the 3 downloads is at least 5 MB/s from this Mac (both models in under about 90 s).

If one fails, a mirror goes to the user as a decision with its cost. Hashes: the sha256 and size of each file are pinned in `voices.MODELS`. `models` checks them after the download. If a file doesn't match, it is deleted and downloaded again once, and a second mismatch raises `DownloadFailed`.

## Premise check (read Pocket TTS 4.0.1)

- Each language's config pins its files to a commit: `weights_path` (gated repo) and `weights_path_without_voice_cloning`, and `tokenizer_path`. Voices come from `get_predefined_voice`, pinned to `a7056f5…` for every language.
- `download_if_necessary` passes a plain path through unchanged. With `load_model(config=<local yaml>)`, whose `weights_path` and `tokenizer_path` are local files, Pocket TTS never touches Hugging Face and never tries the gated repo. So the app can own the download, and the S5 risk (a Hugging Face login silently loading the voice-cloning weights) goes away.
- `has_voice_cloning` is only set to `False` when it falls back from the gated repo, so it reads `True` for local ungated weights. Fitness #9 should check the weights file's sha256, not this flag.

## Method

the spike code (not public), run 2026-11-08 in the evening from the test Mac (home broadband), with plain `urllib`, no `Authorization` header, and no local Hugging Face login read. For the 14 files (per language: `model.safetensors`, `tokenizer.json` and the five voice embeddings):
- a `HEAD` request without following redirects, to read `x-linked-etag`, `x-linked-size` and the redirect target;
- a full download, three times for the two models and once for the small files;
- a `Range: bytes=<half>-` request on each model, compared with the full file's tail.

the spike code (not public) downloads the English files, writes a config with local paths, and loads and speaks one sentence with `HF_HUB_OFFLINE=1`.

Raw data: the spike code (not public) (hash and size per file) and the spike code (not public) (one row per download).

## Results

| Check | Result |
|---|---|
| 1. No login | 18 of 18 downloads returned 200 without `Authorization` |
| 2. Hash known up front | 18 of 18 match. The models and embeddings (LFS/Xet) state their **sha256** in `x-linked-etag`. `tokenizer.json` is a plain git file, so its etag is the **git blob sha1**; its sha256 has to be pinned from our own download |
| 3. Resume | Both models: `Range` returned 206 with 109,514,598 bytes, identical to the full file's tail |
| 4. Speed | Models: 74.0, 75.3, 76.4 MB/s (en) and 68.0, 75.0, 75.9 MB/s (de); median 75 MB/s. The small files are slower per MB (0.3 s per tokenizer, about 0.8 s per embedding) because of per-request overhead |
| Local load | Offline load and first sentence take 2.47 s; 51,840 samples (2.2 s of audio) |

- Size: 507.6 MB for both languages, 14 distinct files with no shared hashes. That's about 7 s at the measured speed, or around 30 s on a 20 MB/s line.
- Redirects: the files are served from `us.aws.cdn.hf.co` (Xet bridge) through a signed URL that expires. The app should always request the `resolve/<commit>/…` URL and follow the redirect, never store the CDN URL.
- Possible skew: one machine, one time of day and fast broadband. A user on a slow line still finishes in minutes; check 4 is far from its limit.

## Decision (rule applied)

All four checks pass, so **the app downloads straight from Hugging Face**, from `resolve/<commit>/…` URLs pinned to the commits in Pocket TTS 4.0.1's configs. We don't run a mirror for now. A mirror only comes back if Hugging Face rate-limits or blocks real users; CC BY 4.0 would allow it.

What `models` (S8) builds from this:
- `voices.MODELS` pins, per language, each file's path, commit, size and sha256 (values in `s7_files.json`). The sha256 for `tokenizer.json` is ours, since Hugging Face only states a git sha1 for it.
- Download to `<file>.part` and resume with `Range: bytes=<size of .part>-`. A 200 instead of a 206 means start again from zero.
- After the download, check the size and the sha256. If either doesn't match, delete the file and download it once more. A second mismatch raises `DownloadFailed`.
- `synth` loads from a config `models` writes, with local paths, so Pocket TTS never goes online and never tries the gated repo.
