# The Homebrew cask (S14)

`tokenvoice.rb` is the template for `Casks/tokenvoice.rb` in the tap repo `andrjucha7/homebrew-tap`.
Users install with:

    brew install --cask andrjucha7/tap/tokenvoice

The cask says `auto_updates true`: Sparkle updates the app in place, and `brew upgrade` leaves it
alone. Updating the cask per release keeps new installs on the newest version.

## Once: create the tap

1. Create the public repo `andrjucha7/homebrew-tap` on GitHub.
2. Add an empty folder `Casks/` (commit a `.gitkeep`).

## Each release

1. Run `scripts/release.sh`, then `scripts/publish.sh`. `publish.sh` writes
   `dist/release-<version>/tokenvoice.rb` with the version and the DMG's SHA-256.
2. Copy that file to `Casks/tokenvoice.rb` in a clone of the tap.
3. Check it: `brew audit --cask --online andrjucha7/tap/tokenvoice` after `brew tap andrjucha7/tap <path to the clone>`.
4. Commit and push the tap.
5. Check the install: `brew install --cask andrjucha7/tap/tokenvoice`.

`brew livecheck` reads the same appcast as the app (`strategy :sparkle`), so it shows when the
tap is behind the latest release.
