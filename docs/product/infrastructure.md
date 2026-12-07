# TokenVoice: hosting and downloads

Decided in the grilling session on 2026-11-08, written up on 2026-11-09. *Revised 2026-12-02 for D24 (the decision record (not public)):* TokenVoice is free and open source. The payment provider, the license Worker, the R2 buckets, Sentry, Supabase and the accounts are gone (D23 had already dropped Supabase and the accounts). The text before D24 is in the git history of this file.

## What runs where

| What | Where | Notes |
|---|---|---|
| ~~Website~~ | ~~Cloudflare, static files~~ | Deleted 2026-12-05 (by the user); the domain is left to expire. The public repo's `README.md` is the project's home, `PRIVACY.md` says what the app sends, and contact is a GitHub issue (S30) |
| Website analytics | Cloudflare traffic statistics from edge data (D22) | No analytics script on the site, so no consent banner. Web Analytics stays switched off. Cloudflare processes IP addresses for it; visitors can object by email (D22, amended 2026-11-11) |
| Source code | A public GitHub repo under MIT, on a fresh history (D24, S30) | `LICENSE` and `CONTRIBUTING.md`; no `FUNDING.yml` |
| Download (`TokenVoice.dmg`) and the Sparkle feed (`appcast.xml`) | GitHub Releases of the public repo (S14). D24 plans no R2 bucket | Built, signed and notarized on the founder's Mac (`scripts/release.sh`), then uploaded with `scripts/publish.sh` (S14, 2026-12-05). Sparkle sends no system profile |
| Voice model, language packs, voice files and tokenizer | Hugging Face, the ungated repo `kyutai/pocket-tts-without-voice-cloning`, at pinned commits | Downloaded per language at onboarding; each file is checked by size and SHA-256 (S8a, S24). Nothing ships in the DMG (S13) |

There's no server we run ourselves and no code we deploy on a vendor. Cloudflare (website), GitHub (repo and Releases) and Hugging Face (models) are vendors; none of them holds customer data. Reply text, audio and usage data never leave the Mac, and there are no crash reports.

## Legal
The terms and privacy policy are drafted from this setup (nothing sold, no accounts, Cloudflare for the website, no reply text leaving the Mac). Cloudflare goes on the sub-processor list for the website's visitor counts (D22).

## Still to check before launch
- Whether the German language pack contains all five voices.
