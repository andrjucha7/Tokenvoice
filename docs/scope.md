# TokenVoice (agent-output-transcriber): scope (v1)

Agreed in the grilling session on 2026-11-07. Updated for the commercial MVP on 2026-11-08; see `product/mvp.md`. Since D24 (2026-12-02) TokenVoice is free and open source: no Basic or Pro.

## What is spoken
- Only the agent's final reply. Code blocks are skipped silently, and markdown is turned into sentences.
- Language (English, German, Spanish or French) is detected once per reply.
- Speech comes from **Kyutai Pocket TTS** for all four languages. It replaces Phonon, because `phonon-40m-de` is CC BY-NC.
- Spanish and French are new as of 2026-11-09 and still need build work: the Pocket TTS weights list both under CC BY 4.0 (the research notes (not public)), but each needs its model files pinned with hashes in `voices.MODELS`, its own sentence preparation, and a language-detection check, and the five voices have to be checked by ear in both languages.
- Five multilingual voices: **Sarah, Nancy, James, Steven and David** (all CC BY 4.0; renamed 2026-11-11 from Jane, Anna, Alba, Charles and Michael). All five are for everyone, and any of them can be a session's own voice (D24).

## Harnesses and terminals
- Works with any harness: Claude Code, Pi and others. The commercial MVP adds Codex CLI, Claude desktop's Code tab and Codex in the ChatGPT desktop app, all through hooks.
- Desktop-app sessions don't use the wrapper. They take their ID from the hook's `session_id`, and focus from the frontmost app.
- Works in any terminal through the PTY wrapper `tokenvoice run <cmd>`, used through aliases (`alias claude='tokenvoice run claude'`, `alias pi='tokenvoice run pi'`).
- One reader app serves every session.
- The wrapper gives each terminal session an ID, as an env var that the hooks inherit.
- The wrapper detects click focus with terminal focus reporting (DECSET 1004). It forwards focus events to the child only if the child turned focus reporting on itself.

## Playback rules
- Only the **current session** plays: the wrapped or desktop session that most recently had focus, even with two splits side by side.
- Switching to an app that isn't a session (browser, Slack, another screen) doesn't pause. The current session keeps speaking, and its new replies play immediately.
- Focusing another session stops the current one, and the new one becomes current. If it has a held reply, that reply plays.
- A reply that arrives in a session that isn't current is held, and the latest one plays when that session becomes current.
- The 2 s rewind applies only when resuming after a manual pause.
- Optional setting "Pause when I leave the terminal", off by default, restores the old behaviour: focus-out pauses, and focus-in resumes about 2 s earlier.
- Nothing plays until a session has been focused once since launch. Unwrapped terminal sessions are always silent.
- A new prompt stops speech. A new reply plays even if playback was paused.
- Every session speaks by these rules; there is no single "voice session" (D24).

## Controls
- Pause/continue, back 5 s, forward 5 s, and replay the reply.
- Global hotkeys act on the current session: ⌃⌥Space, ⌃⌥←, ⌃⌥→ and ⌃⌥R. Every hotkey can be changed in the main window's Hotkeys section, which has a shortcut recorder, conflict warnings and reset.
- Each control has a CLI equivalent, such as `tokenvoice pause` and `tokenvoice back`.

## Voice on/off
- A session speaks only when the voice is on and that session is not muted.
- **Voice on/off (global):** the "Voice On" checkmark at the top of the menu, ⌃⌥M, or `tokenvoice on`, `tokenvoice off` and `tokenvoice voice` (toggle). It is remembered across restarts. The menu-bar icon is dimmed and slashed while it is off.
- **Mute one session:** the speaker icon on the session's header in the overview, ⌃⌥⇧M for the focused session, or `tokenvoice mute` and `tokenvoice unmute` run inside that session. A mute lasts until the session ends.
- Turning off or muting stops speech at once and forgets held and paused replies. Turning on or unmuting stays quiet until the next new reply.
- While silent, nothing plays, not even on request: hotkeys and `tokenvoice` controls do nothing, and clicking a reply in the overview only jumps to its session.
- Replies are still saved and listed in the overview.
- ⌃⌥M and ⌃⌥⇧M are configurable in `config.toml` (`voice` and `mute` under `[hotkeys]`).

## Speed and volume
- **Speed:** 0.75×, 1×, 1.25×, 1.5×, 1.75× or 2×. The pitch stays the same.
- **Volume:** 10% to 100% in steps of 10.
- Both are global, apply at once (even mid-reply) and are remembered across restarts.
- Set them from the Speed and Volume submenus, with ⌃⌥+ / ⌃⌥- (faster/slower) and ⌃⌥↑ / ⌃⌥↓ (louder/quieter), or with `tokenvoice speed 1.5|up|down` and `tokenvoice volume 70|up|down`. Stepping past either end does nothing.
- The + and - hotkeys use the keys that type + and - on the current keyboard layout (on QWERTZ, the keys next to Ü and the period).
- The hotkeys are configurable in `config.toml` (`faster`, `slower`, `louder` and `quieter` under `[hotkeys]`).
- The overview's top line shows the setting, such as "1.25× · 70%", only when it isn't the default.
- Back/forward 5 s and the 2 s rewind on resume count speech time, not listening time.

## Overview
- A menu-bar icon, plus a floating panel toggled by ⌃⌥V. Both show the same view.
- It lists replies grouped by session, with the most recent session first.
- Each session is compact by default and shows its last 3 replies. A "Show 7 more" chevron expands it to the last 10, and it stays expanded until the panel closes.
- Status dot (the title takes the same color):
  - ● Green: the current session. It pulses while audio plays.
  - ● Yellow: alive, but not the current session.
  - ○ Grey, hollow: the session has ended.
- Header controls appear on hover, to the right of the title: 🔊 mute, – dismiss, ✕ revoke.
  - A muted session always shows a slashed speaker. A revoked session shows no speaker icon.
  - **Dismiss** hides the session until its next reply.
  - **Revoke** deletes the session's stored history and keeps it silent until the agent is restarted there, which gives it a new session ID and starts it from scratch. A 5-second undo toast follows.
- The main app window (⌘,) shows the same sessions, plus the Voices, Hotkeys, Integrations, General and Account sections. See `product/mvp.md`.
- Each row shows a title (the first heading, or about 8 words), a session line such as `PA · main · Claude · Pane` with the full path on hover, and a relative time.
- Clicking a row switches to that session, then plays the reply there. The reply waits for focus for about 30 s.
  - **Pane:** jumps to the exact tab through a `pane://` link.
  - **Terminal.app:** jumps to the exact tab through AppleScript, matched by tty.
  - **Cursor and other terminals:** activates the app, and the reply plays when the session gets focus.

## Running and storage
- Starts at login. `tokenvoice serve` runs it in the foreground for debugging.
- The full reply text is stored locally as plain text and excluded from Time Machine. No audio is stored; it's regenerated on replay.
- Caps: 10 replies per session, 50 KB per reply (longer replies are truncated), 20 MB in total with the oldest evicted first, and sessions expire after 7 idle days.

## Agents on a remote host (VPS over SSH)
Claude Code and Pi on a VPS speak on the Mac like local sessions: the same focus rules, controls and overview label ("PA · main · Claude · switela"). Clicking a row jumps to the Mac tab that holds the SSH session.
- **One-time setup:** run `tokenvoice remote setup user@host [--name N]` on the Mac. It needs python3 on the host. It installs the hook, the Pi extension (if `~/.pi` exists) and a per-host token, and merges the hook into the host's `~/.claude/settings.json` after writing a `.bak`. It refuses if the home directory or `~/.claude` is group- or world-writable. Rerunning it rotates the token. It offers to add `alias ssh='tokenvoice ssh'` to `~/.zshrc`.
- **Connecting:** `tokenvoice ssh` wraps an interactive login to a registered host with a loopback-only reverse tunnel on a random port. Every other ssh use passes through unchanged.
- **Security:**
  - The host token can only post prompts and replies for sessions on that host.
  - Jump targets come only from the Mac.
  - A reply is capped at 50 KB, and a host can send 10 replies a minute.
  - Files are 0600.
  - Registered hosts are listed in the menu bar. `tokenvoice remote forget <host>` revokes the token, and `tokenvoice remote list` shows the hosts.
- **Disconnects:** replies that arrive while disconnected are dropped, and an SSH drop counts as closing the tab.
- **Not supported:** an offline queue, tmux, mosh and Termius.

## Not in v1
Word skip, narration between tool calls, chat panels in IDE extensions, and tmux support. The desktop chat apps (Claude's chat tab, ChatGPT, Gemini and Grok) come after the MVP; see `product/roadmap.md`.
