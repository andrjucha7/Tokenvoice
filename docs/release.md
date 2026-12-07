# Going public and releasing (S30)

The founder runs these steps on their own Mac. No agent creates, renames or pushes a GitHub repo.
Run the commands from the private checkout unless a step says otherwise.

## 1. Make the public copy

1. Merge the S30 pull request into `build/v1`, then check out `build/v1` and pull.
2. Export the tracked tree as a fresh history:

       scripts/export_public.sh ~/Desktop/tokenvoice-public

   Result: the script prints `secret scan: ok` and the number of files. `~/Desktop/tokenvoice-public`
   holds one commit by `andrjucha7 <205398352+andrjucha7@users.noreply.github.com>` and no remote.
3. Check the copy:

       cd ~/Desktop/tokenvoice-public
       git log --format='%an <%ae> | %cn <%ce> | %s'
       git ls-files | less
       uv sync --extra dev && uv run pytest -q && (cd app && swift run TokenVoiceChecks) && (cd integrations/pi && bun test)

   Result: one commit, none of the private files (see "What stays private" below), and the gate passes.

If the secret scan fails, the export writes nothing. Fix the file it names in the private repo,
commit, and run the export again.

## 2. Swap the repos on GitHub

1. Rename the private repo, so the public one can take its name:

       gh repo rename TokenVoice-private --repo andrjucha7/TokenVoice --yes

2. Create the public repo and push the export:

       gh repo create andrjucha7/TokenVoice --public --description "Reads AI coding agent replies aloud with on-device voices" --homepage https://github.com/andrjucha7/TokenVoice
       cd ~/Desktop/tokenvoice-public
       git remote add origin https://github.com/andrjucha7/TokenVoice.git
       git push -u origin main

3. In the private checkout, point `origin` at the renamed repo:

       git remote set-url origin https://github.com/andrjucha7/TokenVoice-private.git

4. Archive the private repo only after the public repo works (after section 4):

       gh repo archive andrjucha7/TokenVoice-private --yes

The private repo keeps the old history and the private files (see "What stays private" below).
After the first push, carry changes to the public repo as normal commits; run the export again only for a new fresh start.

## 3. Create the Homebrew tap

1. Create the tap repo and clone it:

       gh repo create andrjucha7/homebrew-tap --public --description "Homebrew tap for TokenVoice" --clone
       cd homebrew-tap
       mkdir Casks

2. Add the cask after the first release (section 4, step 3): copy `dist/release-<version>/tokenvoice.rb`
   from the TokenVoice checkout to `Casks/tokenvoice.rb`, then:

       git add Casks/tokenvoice.rb
       git commit -m "tokenvoice <version>"
       git push

`packaging/homebrew/README.md` has the per-release steps for the cask.

## 4. The first real release

Run these in a clone of the public repo, on the Mac with the Developer ID certificate, the
`tokenvoice-notary` Keychain profile and Sparkle's EdDSA key.

1. Build, sign, notarize and staple the DMG:

       scripts/release.sh

2. Check the upload without sending anything, then publish:

       scripts/publish.sh --dry-run
       scripts/publish.sh

   Result: GitHub Releases of `andrjucha7/TokenVoice` shows `v<version>` with the DMG and `appcast.xml`.
3. Add the cask to the tap (section 3, step 2), then check it:

       brew audit --cask --online andrjucha7/tap/tokenvoice

## 5. Sign-off checks after the release

1. Publish a release with `scripts/publish.sh` (section 4).
2. On a Mac with an older TokenVoice installed, click **Check for Updates…**.
   Result: Sparkle offers the new version and installs it.
3. On a Mac without TokenVoice, run:

       brew install --cask andrjucha7/tap/tokenvoice

   Result: TokenVoice is in `/Applications` and opens.

## What the secret scan checks

`scripts/scan_export.py` runs inside the export, on the copy, before the commit. The rules are in
`scripts/scan_rules.py`:

- **Secret files, by name, never read:** dotenv files, the removed license code's dev key module
  (`_dev_keys.py`), certificate and key files (`*.pem`, `*.p12`, `*.p8`, `*.key`), SSH keys,
  keychains, provisioning profiles, credential files, `.netrc`, `.pypirc`, `.npmrc`, the old
  entitlement test keys (`tests/fixtures/entitlement/`) and Claude Code's local settings.
- **Secrets in text files:** private key blocks, AWS, GitHub, Hugging Face, Slack, Polar, Stripe
  and `sk-` tokens, and a long literal assigned to a name with SECRET, PRIVATE_KEY, SIGNING_KEY,
  API_KEY, TOKEN or PASSWORD in it.
- **Email addresses:** only GitHub noreply addresses, `noreply@anthropic.com`, `git@github.com` and
  the address in the VT323 font's licence may appear. Every author and committer email in the private
  repo's history (except noreply ones) counts as personal and is refused everywhere.
- **Renamed secrets:** a file with the same bytes as any secret file in the private repo's history.

`tests/test_public_export.py` plants a case for each rule.

## What stays private

The export leaves out these paths (the `PRIVATE` list in `scripts/export_public.sh`, decided 2026-12-05):

- the research notes, the spike code and the retired pricing page (Q7): docs/research, spikes, docs/product/pricing.md;
- the decision record, the product vision, the brainstorm, the build plan and the hive settings (Q10):
  docs/architecture/README.md, docs/product/vision.md, docs/product/brainstorm.md, docs/BUILD-PLAN.md, .hive.toml.

`scripts/export_links.py` removes them from the copy and turns every Markdown link or backticked path to
them into plain text, such as "the research notes (not public)". The export prints how many it changed.
The private repo keeps every file unchanged.
