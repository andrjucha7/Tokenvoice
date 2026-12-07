# Quantum map

Status: decided 2026-11-08 (D2, D4–D7, D20, D21). See `README.md`. Characteristics are referenced by rank from `characteristics.md`. Module design inside each quantum is in `../code-design.md`.

> *Amended by D24 (2026-12-02):* TokenVoice is free and open source. The entitlement cache, the Free/Pro gating and the sign-in session leave Q2 (S31, S32). Supabase, the payment provider, Sentry and the R2 model copy are gone, and so are their links below (Q2 → Supabase, Q2 → Sentry); the payment provider's links are removed from this page. Q2's outbound links are the model download from Hugging Face at pinned commits (S8a) and the Sparkle feed. Q4 is no longer Pro.

```
 ┌─ Q1 Capture adapters (one per agent session; copied files, own deploy) ───────┐
 │ tokenvoice run (PTY wrapper) · tokenvoice_hook.py (Claude, Codex) · Pi ext    │
 │ desktop-app hooks (Claude Code tab, Codex in ChatGPT)                          │
 └──────────────┬───────────────────────────────────────────────────────────────┘
                │ HTTP 127.0.0.1 + token, fire-and-forget (≤300 ms / ≤1 s)
 ┌─ Q4 Remote capture (VPS, post-MVP, D4) ─┐ via ssh reverse tunnel,
 │ tokenvoice_hook.py · Pi ext · host token      ├─▶ scoped host token
 └───────────────────────────────────────────────┘    │
                ▼                                     ▼
 ┌─ Q2 Mac app (one bundle, Sparkle) ────────────────────────────────────────────┐
 │  tokenvoiced (embedded Python)  ◀── GET /state, POST /command ──  TokenVoice.app (Swift)
 │  conductor · synth · player · store · server · jumper   supervises ─▶  menu bar · panel ·
 │  entitlement cache · Free/Pro gating                    sign-in session ─  hotkeys · main window
 └──┬───────────────┬──────────────────┬────────────────┬─────────────────────────┘
    │ HTTPS, daily  │ HTTPS, first run │ HTTPS, periodic │ HTTPS, opt-in
    ▼               ▼                  ▼                 ▼
 Supabase        R2 models /        Sparkle appcast   Sentry
 (accounts,      Hugging Face       (R2, downloads.   (crash reports)
 entitlement)                      website domain)
```

| Quantum | Parts | Binding characteristics | Availability target | Deploy | Scales by | Fails how / user sees | Single points of failure |
|---|---|---|---|---|---|---|---|
| **Q1 Capture adapters** | wrapper, Claude hook, Codex hook, Pi extension, desktop-app hook path | 2 (non-interference), 1 | Must never reduce the agent's own availability | Copied out of the bundle by onboarding (not symlinked, iCloud). Cadence is set by install/re-install, **not** by app updates | One instance per agent session | tokenvoiced down → reply silently dropped, agent unaffected. Wrong install → no speech for that harness, shown in Integrations | The harnesses' hook contracts, some undocumented (`client`, `CLAUDE_CODE_ENTRYPOINT`, `transcript_path`) |
| **Q2 Mac app** | tokenvoiced, TokenVoice.app, store on disk, model weights, `config.toml`, token file | 1, 3, 5 | Up while logged in. tokenvoiced restarts within 30 s (backoff 1 s → 30 s) | One signed, notarized bundle with Sparkle updates. App and daemon always ship together | One per Mac user | tokenvoiced crash → silence and lost held/paused replies until restart, history kept. App crash → daemon exits (`TOKENVOICE_SUPERVISED`), restarted at login | Audio device, model weights on disk, the embedded Python runtime |
| **Q4 Remote capture** (merged to `main`, dormant until post-MVP; Pro, D4) | hook and Pi extension on a VPS, per-host token, `tokenvoice ssh` reverse tunnel | 1, 2 | Best-effort. Works only while an SSH login through `tokenvoice ssh` is open | `tokenvoice remote setup` per host, stdlib only (fitness #7) | One per registered host | Tunnel down → replies dropped, counted as tab closed. No offline queue | The SSH session |
| External: Supabase (accounts and functions), Cloudflare R2 (downloads, models), Hugging Face (fallback), Sentry | vendor-run; the Supabase functions are our code (D20) | 4 | Vendor SLA | n/a | n/a | See links | n/a |

## Links between quanta

| From → to | What crosses | Communication | Consistency | Coordination | Contract | If the target is down |
|---|---|---|---|---|---|---|
| Q1 → Q2 | session start/end, focus, prompt, reply text | sync HTTP, but fire-and-forget with a 300 ms / 1 s timeout | eventual | choreographed | loose JSON plus a version header (D5, D6). Route table in `../code-design.md` | Event dropped. The agent is unaffected (rank 2) |
| Q4 → Q2 | prompt, reply only (scoped host token, 10 replies/min, 50 KB) | same as Q1, over the tunnel | eventual | choreographed | as Q1 (D5). Route scope enforced by fitness #6 | Dropped |
| App → tokenvoiced (inside Q2) | `GET /state` poll (0.5 s / 2 s), commands, settings | sync | atomic per request | orchestrated (app asks, daemon decides) | strict-ish: `test_state_contract.py` plus a shared fixture | Panel shows offline. The supervisor restarts the daemon |
| Q2 → Supabase | sign-in, signed entitlement (plan, expiry, Mac ID) | sync HTTPS from the Swift app only (D21), daily once the entitlement is older than 24 h | eventual (cached, signature checked offline) | orchestrated | Supabase Auth plus our function; signature with a built-in public key (D20) | Cached entitlement used. Pro moves to Basic only after expiry (7 days) plus grace (7 days). Speech never waits on it |
| Q2 → R2 / Hugging Face | model weights | sync HTTPS download | n/a | orchestrated by onboarding | `manifest.json` checksums | Falls back to Hugging Face at a fixed commit. If both fail: **no speech on first run** |
| Q2 → Sparkle feed | appcast, DMG | sync HTTPS | n/a | orchestrated | Sparkle EdDSA signature | Stays on the current version |
| Q2 → Sentry | scrubbed crash reports, opt-in | async | n/a | n/a | vendor SDK | Report lost |
| Q2 → terminals (jumper) | `pane://` links, AppleScript, `open -b` | sync subprocess | n/a | orchestrated | Pane CLI, Terminal.app AppleScript | Falls back to activating the app |

## Boundary decisions

1. **Versioned Q1/Q4 → Q2 contract (D5, D6).** Adapters are copied files on their own deploy cadence, so after a Sparkle update an old hook can talk to a new daemon. Each adapter sends `X-TokenVoice-Adapter: <name>/<version>`. tokenvoiced accepts the current and previous versions. At launch the app silently re-copies any adapter older than the bundled one (D5). An older hook is still accepted, best effort, and Integrations shows "Update needed". Only a payload that can't be parsed is rejected (D6). Add a contract test that drives the daemon with the payloads the shipped adapters produce.
2. **Desktop-session focus (D7).** `mvp.md` says `NSWorkspace` (the frontmost app). Fitness #1 keeps AppKit out of the conductor, so either the Swift app observes it and posts `Focus` events (desktop playback then depends on the app running, which it always does in practice), or tokenvoiced uses PyObjC in an adapter. **Decided:** the Swift app posts it, so AppKit stays in one place. Accepted cost: under a hand-run `tokenvoice serve`, desktop sessions only get focus while the app is running.
3. **App and daemon stay one quantum (no split).** Integrators: one bundle, one update, shared config and token, one supervisor. Disintegrators: two languages, two failure domains. Those are already handled by the supervisor. No change.
4. **Remote capture (Q4): decided D4.** It's post-MVP and Pro only, so the merged code stays dormant and the MVP is Mac-local. When it is picked up, it must adopt the versioned adapter contract from change 1.
