# Data ownership and workflows

Status: decided 2026-11-08 (D3, D8–D12, D20, D21). See `README.md`. Quanta are named in `quanta.md`.

> *Amended by D24 (2026-12-02):* TokenVoice is free and open source. These rows are gone: the Free-tier voice session and switch cooldown (S31), Account, Entitlement and Sign-in session (S32), and Crash reports, and the R2 copy of the voice models. They stay below as history. The subscription and the workflow "Upgrade, entitlement refresh and cancel" (checkout, webhooks and cancel flow) are removed from this page.

## Entities

| Entity | System of record | Copies (and refresh) | Writers | Stored where, how long | Decision |
|---|---|---|---|---|---|
| Session (id, meta, current/alive, muted, dismissed) | tokenvoiced conductor, in memory | App's view via `/state` poll | Wrapper, hooks, app and CLI, all through `conductor.handle` (delegated writes, single owner) | RAM. Lost on daemon restart, rebuilt from the next events | `../code-design.md` |
| **Revoked sessions** | tokenvoiced | — | App (✕), via the conductor | `settings.json`, kept 7 days (the session expiry), so a revoke survives a daemon restart | `mvp.md` § 5, **D8** |
| Reply text | store (JSONL under `~/Library/Application Support/TokenVoice/`) | Player LRU (rendered audio, RAM), app view, the harness's own transcript (not ours) | store, via the conductor only | Local disk, excluded from Time Machine. Caps: 10 per session, 50 KB, 20 MB, 7 idle days. Revoke deletes it | `../scope.md` § Running and storage, rank 1 |
| Playback position, held and paused replies | conductor / player, RAM | — | conductor | RAM only. Lost on restart (acceptable) | — |
| **Runtime settings** (voice on/off, speed, volume, the voice per session) | Today: tokenvoiced, `settings.json` in the data dir (atomic replace) | App view | tokenvoiced (CLI, hotkeys, menu) | Local disk | **D3** |
| **User config** (hotkeys, pause-on-leave, default voices, storage limits, daemon paths) | `config.toml`. `mvp.md` § 6 says the main window writes it and it is "the single source of truth", hand edits included | tokenvoiced reads it | The main window (Swift) and hand edits. tokenvoiced and the app only read it (D3) | Local disk | **D3**: split by owner (below) |
| Free-tier voice session and switch cooldown | tokenvoiced | App view | tokenvoiced | `settings.json`, so restarting the daemon doesn't reset the cooldown (bypass stays an accepted risk) | the retired pricing page (not public), **D8** |
| **Account** (email, sign-in identity, Macs) | Supabase (Frankfurt) | — | Supabase Auth, our functions, the Account section on the website | Vendor database, until the account is deleted | `../product/infrastructure.md`, **D20** |
| **Entitlement** (plan, expiry, Mac ID, signature) | Supabase function (issues it) | tokenvoiced cache. Expires 7 days after issue; refreshed daily once older than 24 h; 7 days of grace after expiry | Issued by Supabase; written to the Mac's cache by tokenvoiced only | Owner-only (0600) file in the data dir. Deleted on uninstall or sign-out | **D12, D20** |
| Sign-in session (Supabase refresh token) | Supabase Auth | Mac copy | The Swift app only (D21) | Keychain. Removed on sign-out, uninstall and account deletion | **D20, D21** |
| Local API token | tokenvoiced (creates it) | Read by the app, hooks and CLI | tokenvoiced | 0600 file in the data dir | Fitness #2 |
| Remote hosts and host tokens (Q4) | Mac host registry (`hosts.py`) | Token file on the VPS (0600) | `tokenvoice remote setup` / `forget` | Mac data dir and the VPS home dir. Rotated on rerun | Q4 scope (dormant, D4) |
| **Integration footprint** (our entries in `~/.claude/settings.json`, `~/.codex/hooks.json`, the shell rc aliases, the PATH symlink) | The files belong to Claude Code, Codex and the user. We are a co-writer of files we don't own | `install-manifest.json` (D10) | Onboarding, uninstall, the harness itself and the user | User's home dir | `mvp.md` § 3, **D10** |
| Voice model weights | Hugging Face, at pinned commits (S7); ~~our R2 copy~~, gone with D24 | Local copy, downloaded once and checked by hash | Onboarding | Data dir, kept until uninstall | `../product/infrastructure.md` |
| Crash reports | Sentry | — | App and daemon, opt-in | Vendor, reply text scrubbed | Rank 1 |

**D3 — settings ownership (decided 2026-11-08).** Two stores with clear owners: tokenvoiced owns `settings.json` (anything the CLI, hotkeys or the menu change at run time: voice on/off, speed, volume, the voice per session; ~~Free voice session~~, gone with D24). `config.toml` is user-authored (hotkeys, pause-on-leave, voices, limits, paths): the main window writes it, tokenvoiced and the app only read it and reload on change. Any setting that must be changeable from the CLI lives in `settings.json`, not in `config.toml`. The window changes runtime settings through the API, never by writing `settings.json`. Rejected: tokenvoiced as the only writer of `config.toml`, because hand edits would race the daemon's writes.

**D10 — footprint manifest.** Onboarding records each change (file, our entry or marker, backup path) in `install-manifest.json`. Uninstall removes only our marked entries and never restores a whole backup over the file, because Claude Code or the user may have edited it since.

## Workflows

### Reply → speech — Time Travel (sync post, eventual, choreographed)

| Step | System | On failure | Compensation | Idempotent on | Reconciled by |
|---|---|---|---|---|---|
| 1 Harness fires `Stop` / `agent_settled` | Q1 hook | Hook exits 0 and nothing is sent | none (accepted loss) | — | — |
| 2 `POST /session/{id}/reply` | Q1 → Q2 | Timeout → dropped | none | (session id, text): a reply identical to that session's latest reply is ignored (D9). Accepted limit: an identical answer given twice in a row stays silent | — |
| 3 `store.add` and the conductor decides (play / hold) | Q2 | Write error → logged, still played from memory | — | the same key | `store.prune` on every write (fitness #3) |
| 4 synth → player | Q2 | A bad sentence is skipped. `SynthUnavailable` → silent, shown in the panel | — | — | — |

**Risks:** low: nothing to compensate, and loss is the accepted failure mode under rank 2.

### Onboarding install / uninstall — Fairy Tale (sync, eventual, orchestrated by the app)

| Step | System | On failure | Compensation | Idempotent on | Reconciled by |
|---|---|---|---|---|---|
| 1 Detect harnesses | Q2 | Item unticked | — | — | — |
| 2 Install the hooks (Claude, Codex) | User files owned by the harnesses | Stop, show the error, keep the earlier steps | Remove our entries (manifest) | Our marker in the entry | Integrations status check at every launch, with silent adapter re-copy (D5) |
| 3 Shell aliases (with backup) | User's rc file | Same | Remove our marked block | Marker comment | Same |
| 4 PATH symlink | `/usr/local/bin` or `~/.local/bin` | Same | Remove the symlink if it points at us | Link target | Same |
| 5 Model download | Hugging Face (~~R2 first~~, gone with D24) | Retry with resume, otherwise "voices not installed" | Delete the partial file | Hash | Hash check at launch |
| 6 Test sentence | Q2 | Show the error | — | — | — |

**Risks:** the user or the harness edits these files between install and uninstall (proposal B). Detecting the desktop-hook entry point depends on undocumented fields.

### App update → adapter refresh — Fairy Tale

Sparkle replaces the bundle → the app restarts the daemon → at launch, compare the bundled adapter versions with the installed copies → re-copy if they are older (the same steps as onboarding step 2, no prompt). On failure the old adapters keep working thanks to D6 (older adapters are still accepted). **Risk:** without that check, updates silently leave stale hooks behind.

### Remote host setup / forget (Q4, post-MVP per D4) — Fairy Tale

Setup: SSH → check permissions → copy the files → merge `~/.claude/settings.json` (with a `.bak`) → write the host token on the VPS → register it on the Mac. Compensation if the Mac registration fails: the token on the VPS is useless (unknown to the Mac), so it is harmless. Forget revokes the token on the Mac. *Gap:* it leaves the hook installed on the VPS. When Q4 is picked up (D4), decide whether `forget` also removes it over SSH when the host is reachable.

### Revoke with a 5 s undo (single system, noted for safety)

**D11:** revoke is a soft delete. The session is hidden and silenced at once, and its history is deleted only when the toast expires. A daemon restart within the 5 s commits the delete.
