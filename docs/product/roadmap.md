# TokenVoice: roadmap after the MVP

Agreed in the grilling session on 2026-11-08. The order is a recommendation, and each item still needs its own scope pass.

## Next: more terminal harnesses
All use documented hooks or plugins. See the research notes (not public).
1. **OpenCode:** a plugin on `session.idle` that reads the last assistant message. Effort S.
2. **Gemini CLI and Antigravity CLI:** Gemini's `AfterAgent` hook includes `prompt_response`. Antigravity's `Stop` hook needs `transcriptPath`. One adapter covers both. Effort S–M.
3. **Aider:** `--notifications-command` plus tailing `.aider.chat.history.md`. Effort S–M.
4. **Cursor agent:** the `stop` hook plus the undocumented `transcript_path`. Effort M.

## Then: agents on a remote host
Claude Code and Pi on a VPS over `tokenvoice ssh`. It's built and merged to `main` (PR #3), dormant until after the MVP (D4). Before merging, adopt the versioned adapter contract (`../architecture/quanta.md`).

## Then: a "Read selection" hotkey
A hotkey that speaks the selected text or the clipboard in any app. It's a permission-light fallback that covers every desktop chat app on day one.

## Then: desktop chat apps
Claude's chat tab, ChatGPT, Gemini, and Grok (no native Mac app found, so grok.com).
- **First a spike:** dump the Accessibility trees of Claude (Electron, needs `AXManualAccessibility`), ChatGPT and Gemini on macOS 26, and check whether Screen Recording is also required.
- If the spike passes, use the Accessibility API. It's turned on per app, with the consent text: *"To read replies from ChatGPT/Claude, TokenVoice needs Accessibility access. It reads only the reply text of the app you enabled. Nothing is recorded, stored outside your Mac, or sent anywhere."*
- Detecting the end of a reply is a heuristic, for example the Stop button disappears or the text stays unchanged for about 1.5 s. It breaks on app redesigns, so budget for upkeep.
- A browser extension for the web versions, and for Grok.
- Screen recording with OCR was rejected: it only sees visible text, OCR is error-prone, it can't tell speakers apart, and the permission prompt is scarier.
- Watch the ToS. Anthropic and OpenAI prohibit scraping and programmatic extraction of output. The risk for local read-aloud is low but not zero.

## ~~Referral program~~
Dropped by D24 (2026-12-02): TokenVoice is free and open source, so there is nothing to refer to.

## Later candidates
See the brainstorm (not public).
