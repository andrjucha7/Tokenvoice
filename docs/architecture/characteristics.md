# Architecture characteristics

Ranked: when two conflict, the higher one wins. Decided: **D2**, 2026-11-08 (ranking and targets). New checks decided in D13 aren't built yet. Harvested from the product vision (not public), the retired pricing page (not public), `../product/mvp.md`, `../scope.md`, `../code-design.md` and `../spikes/s1-ptts.md`.

| Rank | Characteristic | Why it matters here | Target | Applies to (quantum) | Checked by |
|---|---|---|---|---|---|
| 1 | **On-device privacy** (cross-cutting) | "Your agent's output never leaves your Mac" is the headline claim (the product vision (not public)). Breaking it is a legal and trust failure, not a bug. | Rule: reply text, prepared sentences and audio are never sent off the Mac. The only outbound connections are the model download from Hugging Face and Sparkle's update feed and DMG (D24: no accounts, no license check, no crash reports or other telemetry). The local API binds loopback only and needs a token. | All Mac quanta; remote capture sends *to* the Mac only | Fitness #2 and #8 (the outbound-host allowlist over the Python and Swift sources, D13). |
| 2 | **Agent non-interference** (operational) | TokenVoice runs inside the user's agent sessions. If it ever slows, breaks or blocks an agent, the user uninstalls it. | Rule: hooks and extensions exit 0 within 1 s, the wrapper's I/O is byte-identical apart from focus bytes, and both behave the same when tokenvoiced is down or hangs. | Capture adapters | Fitness #4 and #5 (exist). *New (D13):* the same check for the Codex and desktop-app hook paths. |
| 3 | **Time to first audio** (operational) | The product is "look away and listen". A long gap after the agent stops feels broken. | p95 ≤ 1.0 s from `POST /reply` received to the first audio frame, warm model, M-series Mac. Cold start after launch ≤ 10 s (D2). | Mac app (tokenvoiced) | **Open measurement S5** (Pocket TTS on M4). S1 measured Phonon only (warm first chunk 0.04 s). |
| 4 | **Zero operations** (structural / cost) | One person, cost per user near zero (the product vision (not public) § Business shape). | Rule: no server we operate, no code we deploy on a vendor and no customer data (D24). The vendors are Cloudflare (website), Hugging Face (models), GitHub (repo and Releases: the DMG and Sparkle's feed) and Apple (notarization); anything beyond that needs its own decision. | All | Judgement at design review. |
| 5 | **Commercially licensed speech assets** (cross-cutting / legal) | The whole Phonon → Pocket TTS switch exists because one model was CC BY-NC (`mvp.md` § 1). | Rule: every shipped or downloaded model and voice is on an allowlist with a license that permits commercial use, and each appears on the Acknowledgements screen. | Mac app | *New (D13):* a check that the voice and model IDs in code match the allowlist and the Acknowledgements text. |

**Conflicts this ranking settles:**
- Privacy over quality and latency: no cloud TTS in the MVP, even where it would sound better or start faster. The brainstormed cloud tier (cloud voices, summaries) would need an explicit per-user opt-in and a changed headline claim, not a silent default.
- Non-interference over completeness: when tokenvoiced is down, a reply is dropped rather than queued or retried inside the hook (already the design).
- ~~Zero operations over growth features: referrals wait until after the MVP, then use Supabase records and discounts (D20) rather than a service of our own.~~ There are no referrals since D24.

**Considered, not ranked:**
- *Memory footprint.* Pocket TTS is ~100M params. Track RSS in S5 and promote it if it exceeds ~500 MB.
- *Reversible install.* "Uninstall undoes every change" (`mvp.md` § 3). It is a hard rule, recorded in `data-and-workflows.md` under the onboarding workflow.
- *Playback-rule correctness and testability.* Already carried by the conductor design and its tests (`../code-design.md`).
- *Local API security.* Part of rank 1 (loopback plus token) and of the remote-host token scope (fitness #6).
- ~~*License enforcement strength.* Bypass is an accepted risk (the retired pricing page (not public)).~~ Nothing to enforce since D24.
- *Update reliability.* Sparkle plus notarization. See the adapter version-skew item in `quanta.md`.
