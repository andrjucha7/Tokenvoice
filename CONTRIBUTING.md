# Contributing

Thank you for helping. Questions, bugs and ideas go in a
[GitHub issue](https://github.com/andrjucha7/TokenVoice/issues); there is no other contact.
Open an issue before a large change, so we can agree on it first.

## Set up

You need macOS 14 or later on Apple Silicon, Xcode or the Command Line Tools (Swift 5.9 or later),
[uv](https://docs.astral.sh/uv/) and Python 3.11 or later. The Pi extension's tests need [Bun](https://bun.sh).

    uv sync --extra dev

## Build

    scripts/build_app.sh            # builds TokenVoice.app into ~/.local/share/tokenvoice/build
    scripts/build_app.sh --install  # also copies it to ~/Applications and starts it

`scripts/build_app.sh` is the one supported build. It fetches Sparkle (pinned by its SHA-256 in
`scripts/sparkle.py`), links it and signs the app ad hoc. A plain `swift build` in `app/` also
compiles, so editors and quick checks work, but that build has no updater:
**Check for Updates…** says so. `tests/test_public_export.py::test_a_plain_swift_build_compiles` keeps it that way.

During development you can run the daemon from the checkout: `uv run tokenvoice serve`.

## The test gate

A change goes in only when all three parts pass:

    uv run pytest -q
    (cd app && swift run TokenVoiceChecks)
    (cd integrations/pi && bun test)

The Swift checks run as an executable because neither XCTest nor Swift Testing runs with the
Command Line Tools alone. Some Python tests need the downloaded English model and skip without it
(marker `pocket`).

`tests/test_fitness.py` holds the fitness functions: architecture rules that fail the build when
the code drifts, such as the outbound-host allowlist (#8: the app may contact only Hugging Face
and GitHub) and the voice licences (#9). Do not weaken one to make a change pass; open an issue.

## Where things are

| Path | What |
|---|---|
| `src/tokenvoice/` | `tokenvoiced`, the Python daemon (speech, playback, the local HTTP API) and the `tokenvoice` command |
| `app/` | The Swift menu bar app (`TokenVoice`), its testable core (`TokenVoiceCore`) and the checks |
| `hooks/`, `integrations/pi/` | The adapters the agents run: the Claude Code and Codex hook, the Pi extension |
| `packaging/`, `scripts/` | The release build, Sparkle, the Homebrew cask |
| `docs/` | What the app does and does not do (`docs/scope.md`), the code design (`docs/code-design.md`), the architecture characteristics, quanta and data flows (`docs/architecture/`) and the spike write-ups (`docs/spikes/`) |

## Pull requests

- Write a test first that shows the bug or the new behaviour, then make it pass.
- Keep commits small, one change each.
- Keep keys and tokens out of the repo. Before each release the public export runs a scan for them
  (`scripts/scan_export.py`, rules in `scripts/scan_rules.py`).
- By sending a pull request you agree that your change is published under the MIT licence.

## Releases

Only the maintainer publishes releases, from their own Mac. The steps are in `docs/release.md`.
