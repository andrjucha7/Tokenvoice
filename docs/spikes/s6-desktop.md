# Spike S6: what a hook can see inside the desktop apps

Gates the desktop mode of the hook (slice S6). Opened and closed 2026-11-08. Time box: 2 hours, including the live run.

## Question

Inside Claude desktop's Code tab and inside the Codex desktop app, can the hook tell:
1. that it runs in a desktop app (and not in an unwrapped terminal session, which must stay silent, `scope.md`)?
2. which session it belongs to (`session_id`)?
3. which app it is, as the bundle id that `FrontmostWatcher` will report (D15)?

## Decision rule (written before the live run)

- **Claude:** if the Code-tab hook sees `CLAUDE_CODE_ENTRYPOINT` in {`claude-desktop`, `claude-desktop-3p`} in at least 2 of 2 events, desktop mode for Claude keys on that variable. If not, desktop mode keys on `__CFBundleIdentifier` = the Claude bundle id. If neither, Claude desktop mode is dropped from S6 and listed as a gate gap.
- **Codex:** if the first line of the rollout at `transcript_path` has `originator: "codex_desktop"` in at least 2 of 2 events, desktop mode for Codex keys on it. If not, it falls back to `__CFBundleIdentifier`, the same way as for Claude. If neither, Codex desktop mode is dropped from S6.
- **Bundle ids:** the ids are the ones the probe logs as `frontmost` while each app is in front. `FrontmostWatcher` reports the same `NSWorkspace` value.
- **Budget:** in both apps, the probe's own run time stays far below the hook's 1 s limit (fitness #10). The detection may add at most 50 ms to the hook.

## Free part (done 2026-11-08, no app driven)

Method: read the shipped app code. Claude desktop: `strings`-style search of `/Applications/Claude.app/Contents/Resources/app.asar`, v4.23118.0. Codex: the `codex` 0.144.1 binary (`@openai/codex-darwin-arm64`). Also counted values in local transcripts.

- **Claude desktop sets the entry point.** The env the app builds for every Code-tab session is `CLAUDE_CODE_ENTRYPOINT: n.type === "3p" ? "claude-desktop-3p" : "claude-desktop"`. This is merged into the spawned `claude` process. Hooks are children of that process, so they inherit it. Cowork runs as `local-agent` with its own `CLAUDE_CONFIG_DIR`, which is out of scope.
- **The Claude desktop bundle id is `com.anthropic.claudefordesktop`** (from `Info.plist`).
- **No Code-tab session has run on this Mac yet.** All 36,168 transcript lines say `"entrypoint":"cli"`.
- **The premise "Codex's `client: "Codex Desktop"`" is wrong.** Codex's hook input schemas (SessionStart, UserPromptSubmit and Stop) have no `client` field. Their fields are `session_id`, `transcript_path`, `cwd`, `model`, `turn_id`, `permission_mode` and `hook_event_name`, plus `last_assistant_message` or `prompt`.
  - The desktop app is a separate `Codex.app` (`codex app` downloads it from `persistent.oaistatic.com/codex-app-prod/Codex.dmg`), not a ChatGPT feature.
  - The rollout's first line (`session_meta`) records an `originator`. Codex knows these originators: `codex_desktop`, `codex-tui`, `codex_vscode`, `codex_exec` and `codex-app-server`. Local rollouts show `codex-tui` (2) and `codex_exec` (3).
  - Reading that first line from `transcript_path` is the candidate signal.
- **The Codex desktop bundle id is unknown.** `Codex.app` is not installed. The binary reads managed config from the defaults domain `com.openai.codex`, which is likely the app's id. It is unconfirmed until the live run.
- **The hook process inherits `__CFBundleIdentifier`** from the app that launched its ancestor. In a terminal it is the terminal's id. It is a second signal for both apps.

## Live part (needs the founder: install Codex.app, open two apps)

Setup: the spike code (not public) has project-level hooks for Claude (`.claude/settings.json`) and Codex (`.codex/hooks.json`). They run the spike code (not public), which appends one line per event to `spikes/s6_out/probe.jsonl`. It logs the payload keys, env names, the entry-point values, the rollout originator, the frontmost bundle id and its own run time, never the prompt or reply text. Nothing global is changed.

The desktop apps can't open folders in Documents ("Kein Zugriff auf Dokumente möglich"), so the live run used a copy of the setup in `~/tokenvoice-s6` (outside the repo). Codex runs a project hook only after the user approves it once with `/hooks` in the Codex CLI. The desktop app never asked, and the approval carries over to it.

## Result (live run 2026-11-08)

Claude desktop v4.23118.0; Codex Desktop with CLI `0.167.0-alpha.3.2`. Raw rows: `~/tokenvoice-s6/s6_out/probe.jsonl` (8 rows, names and ids only).

| Run | Events | `CLAUDE_CODE_ENTRYPOINT` | `__CFBundleIdentifier` | Rollout `originator` / `source` | Frontmost | Probe ms |
|---|---|---|---|---|---|---|
| Claude desktop, Code tab | UserPromptSubmit, Stop | `claude-desktop` (2 of 2) | `com.anthropic.claudefordesktop` | n/a | `com.anthropic.claudefordesktop` | 53, 15 |
| Codex Desktop | UserPromptSubmit, Stop | not set | **not set** | `codex_work_desktop` / `vscode` (2 of 2) | `com.openai.codex` | 68, 34 |
| Codex CLI in Terminal | UserPromptSubmit, Stop | not set | `com.apple.Terminal` | `codex-tui` / `cli` | `com.apple.Terminal` | 47, 53 |

- Both apps pass `session_id` in every payload. `TOKENVOICE_SESSION` is never set.
- **Codex's desktop originator is not one fixed value.** One earlier Codex Desktop session (in the spike code (not public), where hooks did not run) recorded `"Codex Desktop"`; the run above recorded `codex_work_desktop`. Neither is the `codex_desktop` this rule expected.
- Codex Desktop sets env vars the CLI doesn't, e.g. `CODEX_INTERNAL_ORIGINATOR_OVERRIDE` and `CODEX_APP_RUNTIME_CLI_PATH` (names only were logged).
- Reading the originator from the rollout's first line takes 0.18 ms p50, 0.37 ms p95 (50 reads).
- The bundle ids are `com.anthropic.claudefordesktop` and `com.openai.codex`.

**Rule applied:**
- **Claude:** met. Desktop mode keys on `CLAUDE_CODE_ENTRYPOINT` ∈ {`claude-desktop`, `claude-desktop-3p`}.
- **Codex:** as written, not met. The exact value `codex_desktop` never appears, and the fallback `__CFBundleIdentifier` isn't set. The signal does exist, though: 2 of 2 events show a desktop originator, and the terminal shows `codex-tui`. Amended after the data, with the founder's go (2026-11-08): Codex desktop mode keys on the rollout originator containing `desktop` (case-insensitive). Risk: a later Codex Desktop with an originator without `desktop` stays silent until the hook is updated.
- **Budget:** met. Detection is an env lookup (Claude) or a first-line read under 1 ms (Codex), far below 50 ms.
