# TokenVoice: commercial MVP

Agreed in the grilling session on 2026-11-08. The current build (see `../scope.md`) is the starting point. This file lists what the MVP adds or changes. *Revised 2026-12-02 for D24 (the decision record (not public)):* TokenVoice is free and open source. There are no tiers, accounts, license keys, payments or crash reports; every feature and every voice is for everyone.

## 1. Voices: switch from Phonon to Kyutai Pocket TTS
- **Why:** `phonon-40m-de` is CC BY-NC, so it can't be sold. Pocket TTS is MIT (code) and CC BY 4.0 (weights), has about 100M params, runs faster than real time on an M-series CPU and streams. Its voices are multilingual, and they were tested by ear in English and German. See the research notes (not public).
- **Both languages move to Pocket TTS**, so there is one engine, one voice set and one model download.
- **Voice lineup.** All five are multilingual, so each speaks English and German.

  | Voice | Gender | Source | License | Voice file |
  |---|---|---|---|---|
  | Sarah | Female | VCTK p339 | CC BY 4.0 | `jane` |
  | Nancy | Female | VCTK p228 | CC BY 4.0 | `anna` |
  | James | Male | Alba MacKenna | CC BY 4.0 | `alba` |
  | Steven | Male | VCTK p254 | CC BY 4.0 | `charles` |
  | David | Male | VCTK p360 | CC BY 4.0 | `michael` |

  *Renamed 2026-11-11 (by the user):* the shown names are our own labels, since CC BY doesn't license a speaker's name. Only the `name` field in `voices.VOICES` changes: the ids (`jane`, `anna`, …), the files `embeddings/<id>.safetensors` and the ids in `config.toml` `[voices]` stay.

- **Excluded:** `cosette` and `jean` are CC BY-NC. `juergen`, `daan` and `rafael` have undocumented licenses.
- **The picker groups the voices by gender, the same in every language:** female is Sarah and Nancy; male is James, Steven and David (James, the Alba MacKenna voice, checked by ear, 2026-11-09).
- **Voice per session:** any of the five voices, for everyone (D24). Without one, the voice comes from the reply's language.
- The `synth` module keeps its interface (`Synth.stream`). `PhononSynth` is replaced by `PocketSynth`, and `ToneSynth` stays for tests.
- **Model download on first launch** from the ungated Hugging Face repo `kyutai/pocket-tts-without-voice-cloning` at a fixed commit, each file checked by hash (S8a). There is no copy of our own (D24: no R2). See `infrastructure.md`.

## 2. Integrations: all hook-based, no extra permissions
See the research notes (not public).

| Integration | Capture | Status |
|---|---|---|
| Claude Code CLI | `Stop` hook (`last_assistant_message`) | Exists |
| Claude desktop, Code tab | The same hooks as the CLI (`~/.claude/settings.json` is shared) | New. Identify with `CLAUDE_CODE_ENTRYPOINT=claude-desktop` (to verify) and the bundle ID |
| Codex CLI | `Stop` hook in `~/.codex/hooks.json` (`last_assistant_message`) | New |
| Codex in the ChatGPT desktop app | The same hooks as the CLI | New. Identify with the `client: "Codex Desktop"` field (undocumented) or the bundle ID |

- **Desktop sessions** don't run under the PTY wrapper. Their session ID comes from the hook's `session_id`, and focus comes from `NSWorkspace` (which app is frontmost), which needs no permission.
- Out of the MVP: Claude's chat tab, ChatGPT chat, Gemini and Grok (see `roadmap.md`).

## 3. Onboarding: fully automatic
On first launch, one checklist screen. Every item is pre-checked and can be unticked:
1. Detect installed harnesses (Claude Code, Claude desktop, Codex CLI, ChatGPT/Codex desktop).
2. Install their hooks.
3. Add the `tokenvoice run` aliases to the shell rc file, with a backup.
4. Symlink the `tokenvoice` CLI onto the PATH.
5. Download the voice model.
6. Play a test sentence.

"Uninstall integrations" (in the menu and the main window) and `tokenvoice uninstall` undo every change.

**Packaging:** the `.app` bundles the Swift UI, an embedded Python runtime that runs `tokenvoiced`, and the CLI. No Python, uv or pip is needed. Distribution is in §7.

## 4. Playback: the last session you worked in keeps speaking
This replaces "only the focused session plays". The full rules are in `../scope.md`.
- The **current session** is the wrapped or desktop session that most recently had focus.
- Switching to a non-session app (browser, Slack, another screen) **does not pause**. The current session keeps speaking, and its new replies play straight away.
- Focusing **another session** stops the current one, and the new one becomes current. If it has a held reply, that reply plays.
- Replies in sessions that aren't current are held until you focus them.
- The 2-second rewind on resume applies only after a manual pause.
- Optional setting "Pause when I leave the terminal", off by default.

## 5. Overview panel changes
- **Compact or expanded per session:** show the last 3 replies, with a "Show 7 more" chevron that expands to all 10. It stays expanded until the panel closes or "Show fewer" folds it back.
- **Header controls on hover**, on the right side of the title: 🔊 mute, – dismiss, ✕ revoke.
  - **Dismiss (–):** hides the session until its next reply arrives, or until you play one of its replies from Sessions.
  - **Revoke (✕):** deletes the session's stored history and silences it until the agent is restarted there (a new session ID starts from scratch). For 5 seconds a red Undo button at the bottom of the panel or main window takes it back.
- **Status dot**, with the title in the same color:
  - ● green: the current session, pulsing while audio plays.
  - ● blue: the session is alive but not current.
  - ○ grey hollow: the session has ended.
  - A muted session shows a slashed speaker icon. A revoked session shows no speaker icon.

## 6. Main app window (new)
It opens with "Settings…" from the menu-bar menu or the gear icon in the panel, by opening TokenVoice from Finder or Spotlight, and by clicking its Dock icon (setup instead, while setup is open). It has no keyboard shortcut. A launch at login opens no Settings window; setup still opens until it is finished. The Dock icon shows only while a window is open. It writes `config.toml` for user-authored settings, so hand edits keep working. Runtime settings that the CLI and hotkeys also change (Voice On, speed, volume, a session's own voice) belong to `tokenvoiced` and go through its API (D3, `../architecture/data-and-workflows.md`).

| Section | Contents |
|---|---|
| Sessions | The panel's session list, larger: full history, search, voice per session |
| Voices | Voice picker with preview, default voice per language, speed, volume |
| Hotkeys | Every action with a "record shortcut" field, conflict warnings, "Reset to default" |
| Integrations | Detected harnesses, install and uninstall, status (hooks installed, aliases active) |
| General | Start at login, "Pause when I leave the terminal", storage limits, Voice On, Acknowledgements (S32 moves them here from the Account section) |

## 7. Release
*Revised 2026-12-02 for D24:* the accounts, the payments, the signed entitlement, the Basic/Pro gating and the crash reports are gone.
- A public MIT repo on a fresh history, with `LICENSE` and `CONTRIBUTING.md`. No `FUNDING.yml`.
- Signing, notarization, Sparkle updates (no system profile sent), a Homebrew cask, and a publish script on the founder's Mac that puts the DMG and the appcast on the public repo's GitHub Releases.
- No telemetry: no crash reports and no usage analytics.
- The terms of use repeat Kyutai's use terms (lawful use only, no deceptive use, no presenting output as real recordings; TokenVoice offers no voice cloning), plus a privacy policy and the Acknowledgements screen (CC BY 4.0 credits for the Pocket TTS weights and each voice).
- ~~A website with no signed-in part~~: dropped 2026-12-05. The public repo's `README.md` is the project's home, and contact is a GitHub issue (S30).

## Open items
- Confirm that the German language pack contains all five voices.
- Test `CLAUDE_CODE_ENTRYPOINT` and the Codex `client` field to tell desktop hooks from CLI hooks.
- Confirm the per-language voice labels (see section 1).
- `../code-design.md` was updated for the MVP on 2026-11-08 (D14–D19).
