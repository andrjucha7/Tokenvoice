# TokenVoice: code design

Status: v1 modules **built**. The commercial-MVP design was decided on 2026-11-08 (D14–D19 below) and isn't built yet. This file covers modules, interfaces and seams inside the deployables. The architecture in `architecture/` is a fixed input: characteristics (D2), quanta and contracts (D4–D7), data ownership (D3, D8–D12) and the required checks (D13). When something here conflicts with it, the architecture wins, and the conflict is raised as an architecture question.

Scope: `scope.md` (v1) and `product/mvp.md` (commercial MVP).

## Shape

Two quanta from `architecture/quanta.md` have code here: **Q1 capture adapters** and **Q2 the Mac app**. Q4 (remote capture) is merged on `main` but dormant until after the MVP (D4): it runs in dev builds only, and the release turns it off with `REMOTE_HOSTS` in `tokenvoice/build.py` (S19).

```
 Q1  terminal ─ tokenvoice run claude|codex|pi   ← PTY wrapper: session id, focus in/out
       └─ agent; its hook / extension posts replies + prompts
     Claude desktop (Code tab) / Codex Desktop    ← same hooks, no wrapper, id = hook session_id
                │  HTTP 127.0.0.1 + token + X-TokenVoice-Adapter (D5)
                ▼
 Q2  tokenvoiced (embedded Python)   ← all state and decisions: what plays, synth, play, store,
                ▲                       settings, integrations
                │  HTTP 127.0.0.1 + token
     TokenVoice.app (Swift)          ← menu bar, panel, main window, hotkeys, frontmost-app
                                       watcher (D7), supervisor, Sparkle, writes config.toml (D3)
```

- **tokenvoiced owns all state and all decisions.** Adapters and the app send events and commands and render what tokenvoiced reports. The hard logic stays in one testable place.
- **Python, because of the model.** Pocket TTS ships as a Python package. `PocketSynth` replaces `PhononSynth` behind the same `Synth` seam (`mvp.md` § 1).
- **The Swift app is a UI shell (D1)** plus the two things only it can do: watch the frontmost app (D7) and write the user-authored `config.toml` (D3).

## Modules in tokenvoiced (Python)

### `textprep`: markdown → speakable reply (built, extended in S20)
- **Hides:** code-fence removal, markdown stripping, table/heading/bullet handling, sentence splitting and length capping, title extraction, en/de/es/fr detection, the spoken word for a URL per language.
- **Interface:** `prepare(markdown: str, fallback: str = "en") -> Prepared(sentences, title, lang: "en"|"de"|"es"|"fr")`. Pure and never raises. Empty input gives `sentences == []`. The conductor passes the session's language (`store.language(sid)`, its latest reply's) as `fallback`.
- **Language detection:** stopwords plus letters only one language uses, over the whole reply, ignoring code. A language wins only with at least two signals and a lead of two; anything less clear keeps `fallback`.
- **Test seam:** the function itself (table-driven tests).

### `voices`: the licensed voice catalog (new)
- **Hides:** the allowlist from `mvp.md` § 1. For each voice it holds the id, display name, gender, source, license, credit line and tier (Sarah, id `jane`, is free; the rest are Pro). It also holds the per-language defaults and the model id with its license and its hash.
- **Interface:** `VOICES: tuple[Voice, ...]`, `MODELS: dict[lang, Model]` (one Pocket TTS model per language, S5), `get(id) -> Voice` (raises `KeyError`), `default_for(lang) -> Voice`, `acknowledgements() -> str`.
- **Why a module:** rank 5 needs one place that `synth`, the gating, the Voices UI (through `/state`) and the Acknowledgements screen all read. The D13 check compares this catalog with the Acknowledgements text and with every voice id used in code.
- **Test seam:** the data itself, plus fitness #9.

### `synth`: text → PCM chunks (adapter swap)
- **Hides:** loading the Pocket TTS model once, the per-voice conditioning state, the sample rate, and the model path inside the data dir.
- **Interface:** `Synth.stream(sentence, lang, voice_id) -> Iterator[np.ndarray float32 mono]`, `Synth.sample_rate`, `Synth.status() -> {ready, error?}`. The output is deterministic for the same input (fixed seed), so saved positions stay valid on replay. Errors: `SynthUnavailable` (model missing or failing its hash check). One bad sentence is skipped and logged. An unknown `voice_id` falls back to `voices.default_for(lang)`.
- **Changed from v1:** `voice_id` is now an argument, because voices are multilingual and chosen per session. Before that, the voice was fixed per language.
- **Adapters:** `PocketSynth` (real) and `ToneSynth` (tests).
- **Load policy (S5):** English loads at start with all five voice states. German loads on the first German sentence, adding about 450 MB peak RSS. A voice state costs almost nothing once its model is loaded.

### `player`: one reply's audio on a timeline (built)
- **Hides:** the background synthesis thread, sentence offsets, renders of parked replies waiting between sentences while the loaded reply renders (S5), the audio callback, clamped seeking, speed (pitch kept) and volume, and an LRU of rendered replies.
- **Interface:** `load(reply_id, sentences, lang, voice_id, at=0.0)`, `play()`, `pause()`, `seek(delta_s)`, `restart()`, `stop()`, `snapshot()`, `loaded()`, `timeline(step_s)` (the loaded reply's loudness per window and sentence times, for the Listen page, S8b), plus the `speed`, `volume` and `on_finished` attributes. Invariant: one reply is loaded at a time.
- **Adapters for the output:** `SoundDeviceOut` (real) and `ManualOut` (tests).
- **Test seam:** `Player(ToneSynth(), ManualOut())`.

### `conductor`: the rules (deepest module)
- **Hides** every playback rule in `scope.md`:
  - The **current session**: the most recently focused session, wrapped or desktop. Leaving it for a non-session app doesn't pause it. Focusing another session stops the current one and plays that session's held reply. "Pause when I leave the terminal" (from config) brings back the old pause/resume−2 s behaviour.
  - Held replies, the 2 s rewind only after a manual pause, a new prompt stopping speech, the armed reply from the overview (30 s), voice on/off, mute, speed and volume.
  - **New for the MVP:**
    - Dismiss (out of the panel until the next reply; `/state` lists it under `dismissed`, and `Show`, or opening one of its replies, takes it back).
    - Revoke as a soft delete with a 5 s undo (D11).
    - Revoked ids kept 7 days (D8).
    - Duplicate replies ignored (D9).
    - Voice per session, any of the five voices, for everyone.
    - ~~**Free/Pro gating**: only the voice session speaks, a 10-minute switch cooldown (D8), and Pro-only voices.~~ Removed by S31 (D24): every session speaks under the playback rules, and every voice is for everyone.
- **Interface:** `handle(event, now) -> dict` and `state() -> dict`, plus the read-only `test_timeline()` (the test sentence's `player.timeline()`, or None while it isn't loaded; S8b). The clock enters only as `now` and `Tick`.
  - Existing events: `SessionStarted`, `SessionEnded`, `Focus(id, focused, meta?)`, `Prompt(id, meta?)`, `Reply(id, text, meta?)`, `Command`, `Open`, `Voice`, `Mute`, `Speed`, `Volume`, `Tick`, `Finished`.
  - New events: `AppFocus(bundle_id)` (D7, see D15), `Dismiss(id)`, `Show(id)` (S17), `Revoke(id)`, `Undo(id)`, `SetVoice(id, voice_id)`, `ConfigChanged(config, problems)`, `SpeakTest` (S8b: the onboarding's test sentence, outside every session; toggle and pause act on it while it is loaded and unfinished, and a session's focus-in ends it). `LanguageRemoved(lang)` (S24: a reply playing in a removed language stops where it is). The conductor takes an `installed(lang)` callable: a reply in a language that isn't downloaded is stored but never spoken or loaded, `/reply` answers `reason: "language not downloaded: <lang>"`, and play, replay and open answer the same reason; nothing is read in another language's voice.
  - Invariants:
    - At most one session is current.
    - Events for unknown or revoked sessions are ignored, except a `Focus`, `Prompt` or `Reply` that carries `meta`: that registers the session (a desktop session's first prompt, S6). A revoked session's `SessionStarted` is ignored too, until the id expires.
    - A rejected action returns `{ok: false, reason}` and changes nothing. Examples: a voice for an unknown session, or undoing a revoke after its 5 s.
- **Depends on:** `Player`, `Store`, `Settings` and `Jumper`, all passed in.
- **Test seam:** feed event sequences and assert on `state()` and the fake player's calls. Most of the scope rules are tested here.

### `store`: reply history on disk (built, settings move out)
- **Hides:**
  - JSON-lines files under `~/Library/Application Support/TokenVoice/sessions/` and the Time Machine exclusion.
  - The caps: 10 replies per session, 50 KB per reply, 20 MB in total, 7 idle days.
  - Deleting a session (for revoke).
- **Interface:** `add(session_meta, text, prepared, now) -> Reply`, `get(reply_id)`, `recent()`, `repeats(id, text) -> bool` (the text equals the session's latest stored reply, as it would be stored; D9), `delete_session(id)`, `prune(now)`. The caps hold after every call (fitness #3).
- **Change (D16):** `settings()` / `save_settings()` move to `settings`.
- **Test seam:** a real instance on a temp dir.

### `settings`: tokenvoiced's own runtime state (new, D3, D8)
- **Hides:** `settings.json` in the data dir, written by atomic replace, with a schema version and defaults for missing or bad fields.
- **Interface:** `load() -> Settings` and `save(Settings)`. `Settings` is a frozen dataclass that holds:
  - voice on/off, speed and volume;
  - muted ids;
  - revoked ids with their revoke time;
  - each session's own voice.

  A voice session saved before D24 is ignored and left out at the next save.

  Reading never raises: a broken file gives the defaults and is logged.
- **Speed and volume steps:** `SPEEDS` and `VOLUMES` live here, because `load()` checks saved values against them. The conductor imports them and still owns the rules for stepping and rejecting a value.
- **Rule (D3):** only tokenvoiced writes this file. The app changes these values through the API.
- **Test seam:** a real instance on a temp dir.

### `config`: reader for the user-authored `config.toml` (new, D3)
- **Hides:** TOML parsing (`tomllib`), defaults, validation, and noticing changes by checking the file's mtime on `Tick`.
- **Interface:** `load(path) -> (Config, problems: list[str])`, and `ConfigWatcher(path)`: `.current` is the file as it was at start, and `.changed() -> (Config, problems) | None` reloads once per edit (mtime and size). A bad value keeps its default and adds a problem, which `/state` reports so the main window can show it.
- **Rule (D3):** tokenvoiced never writes `config.toml` (fitness #14).
- **Test seam:** the function on temp files.

### ~~`license` module~~ (removed by S32, D24)
- S10 built it and S32 removed it with the rest of the license code: TokenVoice is free and open source, so tokenvoiced checks no plan. Its design is in the git history.

### `integrations`: install, uninstall, status, refresh (replaces `install.py`; D5, D10)
- **Hides:**
  - Harness detection.
  - Merging our marked entries into `~/.claude/settings.json` and `~/.codex/hooks.json`.
  - The marked alias block in the shell rc file.
  - The PATH symlink.
  - Copying adapters out of the bundle (copies, not symlinks).
  - Backups.
  - `install-manifest.json` (D10).
  - Comparing adapter versions with the bundled ones.
- **Interface:** `Integrations(home, data, bundle)` with:
  - `detect() -> list[str]` (the harness names: `claude`, `codex`, `pi`);
  - `install(items) -> Report`;
  - `uninstall(items=None) -> Report`, which removes only the manifest's marked entries (all of them, or only `items`') and never restores a backup over a file; the shared hook copy goes with the last harness that runs it;
  - `status() -> list[ItemStatus]` (installed / missing / "Update needed" / edited by user);
  - `refresh() -> Report`, which re-copies adapters older than the bundled ones without asking (D5).

  Every change is recorded in the manifest before it is made, so a stop half-way still uninstalls cleanly. Uninstall keeps the hook copy while any hooks file, ours or hand-made, still runs it: a missing hook makes `python3` exit 2, which Claude Code takes as "block the prompt".

  Built in S7: `install`, `uninstall` and `detect`, with `Bundle(hook, pi_extension, cli, python)` (since S13 `python` is the interpreter tokenvoiced runs on, with no default; hooks run it as `python -I -B hook`), optional `shell` and `path_env` (test seams for the rc file and the PATH check) and `IntegrationError` (carrying the partial `Report`); `status`, `refresh` and the API routes come in S8.
- **Callers:** onboarding and Integrations in the app (through the API, D17), plus `tokenvoice install` / `tokenvoice uninstall`.
- **Test seam:** a real instance on a temp `home`, with fixture `settings.json` / `hooks.json` / `.zshrc` that the user "edited" between install and uninstall.

### `models`: the voice model download (new)
- **Hides:** the download from Hugging Face at pinned commits (spike S7), resume with `Range`, the hash check against `voices.MODELS`, deleting partial files, and the local Pocket TTS config (`<data>/models/<language>/pocket.yaml`) naming only the downloaded weights and tokenizer.
- **Interface:** `Models(root, fetcher)` with `ensure(progress, langs) -> Path`, which raises `DownloadFailed`, `present(lang) -> bool`, `started(lang) -> bool` (its folder exists), `remove(lang)`, `config(lang) -> Path` and `embedding(lang, voice_id) -> Path` (what `synth` loads). `Downloader(models, on_done(lang), on_removed(lang))` downloads one language at a time in the background for the daemon: `start(langs)` queues or retries those languages and every required one with them (without `langs`, what `wanted()` names: every required language plus every started language; queueing a language marks it started), `resume()` does that at startup once a language is started, so a fresh install downloads nothing until the onboarding chooses (S24), `remove(lang)` deletes one (`ValueError` for a required language, a queued or running download, or files that couldn't be deleted; the daemon then calls `synth.unload`), and `state()` is what `/state` shows as `models`: a per-language `languages` map plus top-level fields summing the required languages and every language that isn't missing. tokenvoiced decides the top-level `state`: `downloading` while any chosen language downloads, otherwise the worst of the required languages (failed, missing, present); an optional language that failed shows only in `languages` (S25). Its `ready` is true once every required language is present, whatever optional ones do; onboarding moves past Voices on it (S25). The daemon warms each required language at launch and when its download ends; optional ones load on their first sentence, and a sentence in a language the catalog lacks is read in the first required one. Which languages are required is `voices.Model.required` (English today), and `/state`'s catalog lists it per language, so the app holds no list of its own.
- **Seam:** `Fetcher.get(url, dest, offset)`. Adapters are `HttpFetcher` and `FakeFetcher` (tests).

### `jumper`: bring a session's terminal forward (built, extended)
- **Interface:** `jump(meta) -> "exact" | "app" | "none"`.
- **Adapters:** `PaneJumper`, `TerminalAppJumper`, and `ActivateJumper`. The last one is the fallback, and it now also covers the desktop apps through their bundle id.

### `server`: HTTP transport (built, extended)
- **Hides:** routing, JSON, the token check, and the adapter version check (D5/D6). It binds 127.0.0.1 only.
- **Adapter versions:** it reads `X-TokenVoice-Adapter: <name>/<version>`.
  - Every version and a missing header are accepted (fitness #13 covers the current and previous versions). Anything older than current, or no header, shows that harness as "Update needed" in `status` (D6).
  - Only a payload that can't be parsed gets a 400.
  - The versions it sees are kept in memory for `/state`.
- **Interface:** the routes below. Each one maps to one `conductor.handle` call or one call to `integrations` or the `Downloader`; `GET /speak/test` reads `conductor.test_timeline()`.

| Route | Body | Use |
|---|---|---|
| `POST /session` | `{id, cwd, branch, harness, terminal, tty, pane_id?, panel_id?}` | wrapper start |
| `POST /session/{id}/focus` | `{focused, meta?}` | wrapper |
| `DELETE /session/{id}` | – | wrapper exit |
| `POST /session/{id}/prompt` | `{meta?}` | hooks (a desktop hook's `meta` registers an unknown session) |
| `POST /session/{id}/reply` | `{text, meta?}` | hooks (desktop hooks send `meta.app` = bundle id) |
| `POST /focus/app` | `{bundle_id}` | the app's frontmost-app watcher (D7, S6) |
| `POST /session/{id}/dismiss` · `/show` · `/revoke` · `/undo` · `/voice` | `{voice_id}` for `/voice` | **new**, panel and main window |
| `POST /command` · `/voice` · `/mute` · `/speed` · `/volume` | as today | hotkeys, CLI, menu |
| `POST /open/{reply_id}` | – | overview click |
| `GET /integrations` · `POST /integrations/install` · `/uninstall` | `{items}`; `/uninstall` with `items` missing or empty removes everything | onboarding and Integrations (D17, S8b) |
| `POST /models/download` | `{langs?}`, plus the required languages always (`[]` fetches just those; 400 for a language not in the catalog) | onboarding's Voices page, Integrations' Retry (S8a), the Voices section's Download (S20) |
| `POST /models/remove` | `{lang}` (400 unknown, 409 for a required language, a running download or a failed delete); a reply playing in that language stops where it is (S24) | the Voices section's Remove (S20) |
| `POST /speak/test` · `GET /speak/test` | – | onboarding's Listen page: play the test sentence (409 while its language isn't downloaded) and read its timeline (404 while it isn't loaded) (S8b) |
| `GET /state` | – | app (0.5 s while the panel is open, otherwise 2 s), `tokenvoice status`. Now also includes the voices, config problems, integration status, the dismissed sessions (`dismissed`, S17) and the last unwrapped session (`unwrapped` `{harness, where, cause, rc, at}` or null, S27). No plan, voice session or `locked` since S31, and no `account` since S32 (D24) |
| `POST /unwrapped` | `{harness, where}` (`claude`/`codex`, `terminal`/`ide`; 400 otherwise) | the hook, for a prompt outside `tokenvoice run` (S27). tokenvoiced keeps the latest `{harness, where, at}` in memory and works out `cause` and `rc` on each `GET /state` from the aliases as they are then (`ide`, `no-aliases`, `aliases-outdated`, `old-window`; the names are in `app/Fixtures/unwrapped-causes.json`), so an install from the command line or a hand edit changes it too. A wrapped `POST /session` for that harness clears it. A host token can't post it |
| `GET /health` | – | supervisor |

### `daemon`: wiring (built, extended)
- Builds `Settings`, `Store`, `Config`, `PocketSynth`, `Player`, `Conductor` and `Server`, and runs the `Tick` thread. On each tick it feeds `ConfigChanged` when the file changed. Since S31 (D24) it feeds the conductor no plan, and since S32 it reads no Mac ID and trusts no signing key. It exits when its supervisor is gone.
- On startup under the supervisor it runs `integrations.refresh()` (D5, D19).

## Modules outside tokenvoiced

### `wrapper` (`tokenvoice run <cmd…>`, Python, Q1, built)
- **Hides:** the PTY spawn, raw-mode stdin, SIGWINCH, session id generation, `TOKENVOICE_SESSION` for the child, the session metadata, and the DECSET 1004 focus filter (it handles sequences split across reads).
- **Interface:** argv in, exit code out, and the child's I/O unchanged apart from focus bytes. Posts are fire-and-forget with a 300 ms timeout.
- **Test seam:** `FocusFilter.feed(bytes) -> (to_child, events)` plus a fake child under a PTY.

### Hook adapters (Q1)
- **One stdlib hook script for Claude Code and Codex (D18):** `hooks/tokenvoice_hook.py --harness claude|codex`. Both send `Stop` with `last_assistant_message`, and the prompt hook sends a prompt.
  - It sends `X-TokenVoice-Adapter: hook/<version>`, always exits 0 within 1 s, and prints nothing.
  - **Session id:** `TOKENVOICE_SESSION` when it runs under the wrapper. Otherwise it uses the hook's `session_id` when the caller is a desktop app, and sends `meta.app` set to the app's bundle id on the prompt and the reply (spike S6): Claude desktop sets `CLAUDE_CODE_ENTRYPOINT=claude-desktop` (`com.anthropic.claudefordesktop`); for Codex Desktop the rollout's first line at `transcript_path` has an `originator` containing `desktop` (`com.openai.codex`).
  - An unwrapped terminal or IDE session never speaks. On macOS its `UserPromptSubmit` posts `/unwrapped` with `{harness, where}` and no text, so the app can say why (S27). `where` is `terminal` (Claude's `CLAUDE_CODE_ENTRYPOINT` is `cli` or unset; Codex's originator is `codex-tui` or `codex_cli_rs`) or `ide` (an entry point or originator naming vscode, jetbrains or an IDE). The SDK, `codex exec`, a Stop and a non-macOS host send nothing.
- **Pi:** `integrations/pi/tokenvoice.ts` as today, plus the version header.
- **Test seam:** run the script with fixture payloads and a fake or hanging tokenvoiced (fitness #5, #10).

### `TokenVoice.app` (Swift, SwiftPM)
- **UI:**
  - The `MenuBarExtra` and the floating non-activating `NSPanel` (it never takes focus).
  - **New:** the main window (⌘,) with Sessions, Voices, Hotkeys, Integrations, General and Account, and the onboarding checklist.
  - Everything renders `GET /state` and sends commands. There's no logic beyond that.
- **`FrontmostWatcher` (new, D7):** observes `NSWorkspace.didActivateApplicationNotification` and posts `POST /focus/app {bundle_id}` for every activation except TokenVoice's own, and once at launch for the app in front (retried while tokenvoiced starts, with the app in front at each try: `LaunchFocus`). tokenvoiced decides what that means (D15).
- **`ConfigWriter` (new, D3):** the main window's only file write. It writes `config.toml` atomically and keeps the user's comments and unknown keys. tokenvoiced picks up the change on its next tick.
- **Hotkeys** via Carbon `RegisterEventHotKey`. The recorder writes `[hotkeys]` through `ConfigWriter`.
- **Supervisor (built):**
  - Runs the embedded Python with `-m tokenvoice.cli serve`. It starts nothing if `/health` already answers.
  - Restarts tokenvoiced with backoff from 1 s to 30 s.
  - Sets `TOKENVOICE_SUPERVISED=1`.
- **Sparkle** updates. ~~Opt-in crash reports through the scrubber (fitness #11)~~: none ship (D24).
- **`TokenVoiceCore`** (state decoding, client, config parse and write, hotkey parsing, and since S8b the `Onboarding` steps, the Integrations rows' actions and the Listen page's `SpeakTimeline` in `Setup.swift` and `Timeline.swift`, behind the `SetupClient` protocol) is checked by `swift run TokenVoiceChecks`.

### ~~`crash`: crash-report scrubber~~ (dropped, D24)
- No crash reports ship, so there is nothing to scrub.

## Rules that must stay true (fitness functions)

Each rule has a check that goes red when the code drifts. They run in `pytest`, `TokenVoiceChecks` or the Pi tests.

| # | Rule | Check | Status |
|---|------|-------|--------|
| 1 | `conductor`, `textprep`, `store`, `settings`, `config`, `filestamp` and `voices` never import `pocket_tts`, `sounddevice`, `subprocess`, network modules or AppKit. Adapters import audio lazily. | `test_fitness.py::test_pure_modules_import_nothing_impure`, `::test_loading_the_core_loads_no_audio_or_ui`; outbound hosts: `::test_outbound_hosts_allowlisted`, `::test_outbound_host_check_catches_planted_urls` (rule 8) | exists (network modules since S8a; `settings` since S3). D24: no other module joins it, and S32 took out the removed license module |
| 2 | tokenvoiced binds 127.0.0.1 only, every route checks the token, and the app talks to loopback only. | `test_server.py`, `test_fitness.py::test_python_binds_nothing_but_loopback`, the app's hosts: `::test_outbound_hosts_allowlisted` (rule 8) | exists |
| 3 | Store caps hold after every write. | `test_store.py::test_caps_hold_after_every_write` | exists |
| 4 | The wrapper never awaits tokenvoiced on the I/O path. The I/O is byte-identical apart from focus bytes. | `test_fitness.py::test_wrapper_io_unaffected_by_hanging_tokenvoiced` | exists |
| 5 | Hooks and the Pi extension exit 0 within 1 s, even when tokenvoiced is down or hangs. | `test_fitness.py::test_hook_returns_fast_all_modes`, `tokenvoice.test.ts` | exists |
| 6 | A remote host's token reaches only `POST /session/<id>/prompt` and `POST /session/<id>/reply`, and only for that host's own sessions. | `test_fitness.py::test_host_token_reaches_nothing_but_its_own_prompt_and_reply` (routes read from `server.py`), `test_remote_server.py` | exists |
| 7 | The files copied to a VPS (`remote_install.py`, `hooks/tokenvoice_hook.py`) import only the stdlib. | `test_fitness.py::test_remote_installer_imports_only_the_stdlib`, `::test_remote_hook_files_import_only_the_stdlib` | exists |
| 8 | Outbound hosts in what ships (Python, Swift, `packaging/Info.plist`, the hook, the Pi adapter) are only loopback, Hugging Face (models) and `github.com` (Sparkle's feed and the DMG on GitHub Releases, S14). The same list holds for the app, tokenvoiced and the adapters, and only `models.py` and `client.py` open URLs from Python. | `test_fitness.py::test_outbound_hosts_allowlisted`, `::test_the_allowlist_holds_only_the_models_and_the_update_feed`, `::test_outbound_host_check_catches_planted_urls` | **new, D13**; D24: Sentry never shipped; S32 removed the license Worker, the payment links and the pricing page |
| 9 | Every voice and model id in code is in `voices`, and each catalog entry appears in the Acknowledgements text with its license. | `test_fitness.py::test_voices_match_allowlist_and_acknowledgements` (also positional voice ids, pinned files in `REPO`, `load_model` only with `config=`; planted cases in `::test_rule9_*`) | exists (S1, S8a); the screen (General → Acknowledgements → **Show**) since S10, in General since S32 |
| 10 | #5 also holds for the hook in Codex mode and in desktop mode (no `TOKENVOICE_SESSION`). | `test_fitness.py::test_hook_returns_fast_all_modes` (parametrized) | exists, wrapped and desktop mode (S6) |
| 11 | A crash event that holds reply text leaves `scrub` with none of it, in Python and in Swift. | `test_crash.py::test_scrub_removes_reply_text`, `TokenVoiceChecks` | retired by D24: no crash reports ship, so there is nothing to scrub |
| 12 | ~~The license cache file is owner-only (0600).~~ | — | retired by D24; S32 removed the file and its test |
| 13 | tokenvoiced accepts the payloads that the shipped adapters (current and previous version) produce. | `test_adapter_contract.py`, with fixtures recorded from the hook and the Pi extension (`tests/fixtures/adapters/`) | exists |
| 14 | Only tokenvoiced writes `settings.json`, and only the app writes `config.toml`. | `test_fitness.py::test_settings_ownership` (a Python or Swift file that names either file, or a variable holding its path, may write no file anywhere, except a short reviewed allowlist of writes to other files) | **new, D3** |
| 15 | The app takes which languages are required from the catalog: no Swift outside the checks names `"en"`, except the reviewed reply badge. | `test_fitness.py::test_swift_decides_nothing_on_the_english_literal` | **new, S25** |

## Decisions
- **D1: app shell. Decided 2026-11-07: a Swift app with a Python core.** All Python with PyObjC was rejected: its UI is clunkier, and starting at login is awkward.
- Architecture decisions D2–D13: see the decision record (not public).
- **D14 (2026-11-08): gating lives in the conductor.** *Superseded by D24 (2026-12-02): there is no gating; S31 removed it.* `entitlement` turns the signed entitlement into `Entitlements` (originally `license` and a key, before D20), and the daemon feeds that to the conductor as an event. The voice-session rule and the cooldown sit beside the other playback rules. Rejected: a separate `gate` module that filters the conductor's events, because it would need the conductor's notion of "current" and "focused", which is a shallow module with joint knowledge.
- **D15 (2026-11-08): desktop focus maps by app.** `AppFocus(bundle_id)` makes the desktop session of that app with the most recent reply or prompt current. Activating any other app changes nothing (no pause), except under "Pause when I leave the terminal". The app can't tell which tab inside Claude desktop is open, so two Code tabs in one app count as one place. A prompt in another session of the app in front makes that session current (S6), and a session that registers while its app is in front becomes current at once. Desktop sessions have no end event; they stay until tokenvoiced restarts.
- **D16 (2026-11-08): `settings` splits out of `store`.** *Since D24 (S31) it holds no voice session or cooldown; the split stands.* Revokes, the cooldown and the voice session (D8) would grow `store`'s settings dict without types. A separate module keeps the D3 ownership rule in one place.
- **D17 (2026-11-08): integrations run in Python, and the app drives them through the API.** One implementation serves onboarding, the Integrations section and `tokenvoice install/uninstall`, and it is testable on a temp home. The app stays a shell (D1).
- **D18 (2026-11-08): one hook script for Claude Code and Codex,** chosen by `--harness`. The payloads match (`last_assistant_message`), so there is one file to version (D5) and one fast-exit test with parameters.
- **D19 (2026-11-08): tokenvoiced runs the adapter refresh (D5) at supervised start.** The app launches it in any case, and Python owns the files (D17).

## Unknowns (spikes before the matching slice)
- **S1–S4:** answered for v1 (`spikes/s1-ptts.md`, `scope.md`).
- **S5:** answered (`spikes/s5-pocket-tts.md`). D2 is confirmed. `synth` preloads all five voices per loaded model, warms English at start and loads German lazily.
- **S6:** answered 2026-11-08 (`spikes/s6-desktop.md`). Claude desktop: `CLAUDE_CODE_ENTRYPOINT=claude-desktop`, bundle `com.anthropic.claudefordesktop`. Codex Desktop (a separate `Codex.app`, not ChatGPT): no `client` field and no `__CFBundleIdentifier`, but the rollout's `originator` contains `desktop` (`codex_work_desktop`, `Codex Desktop`), bundle `com.openai.codex`. Detection costs under 1 ms.
- **S7:** answered 2026-11-08 (`spikes/s7-model-download.md`). Download straight from Hugging Face through `resolve/<commit>/…` URLs pinned to Pocket TTS 4.0.1's commits, with no login and no mirror. There are 14 files (508 MB) for both languages. The sha256 and size of each are pinned in `voices.MODELS`; Hugging Face states the sha256 for the LFS files and only a git sha1 for `tokenizer.json`. `Range` requests resume a download. `synth` loads from a local config, so Pocket TTS never goes online or tries the gated repo.
