# TokenVoice

TokenVoice reads your AI coding agent's replies aloud on your Mac, with on-device voices.
It speaks only the session you work in: switch to another terminal tab and that session takes over.
Reply text and audio never leave your Mac.

It is free and open source (MIT). There are no accounts, no paid tier, no telemetry and no crash reports.

## What it does

- **Speaks the final reply** of Claude Code, Codex and Pi, in the terminal and in the Claude and
  ChatGPT desktop apps. Code blocks are skipped, and markdown is read as sentences.
- **Follows your focus.** Only the current session plays. A reply in another session waits until
  you go back to it. Switching to the browser does not stop the current session.
- **Five voices** from Kyutai's Pocket TTS: Sarah, Nancy, James, Steven and
  David. They speak English, German, Spanish and French, and each session can have its own voice.
- **Controls** in the menu bar panel, with global hotkeys (⌃⌥Space pause, ⌃⌥← and ⌃⌥→ skip 5 s,
  ⌃⌥R replay, ⌃⌥M voice on or off) and a `tokenvoice` command (`tokenvoice pause`, `tokenvoice mute`, …).
- **Sets itself up.** On first launch a checklist installs the hooks for the agents it finds and
  downloads the voice model.

## Install

TokenVoice needs macOS 14 (Sonoma) or later on Apple Silicon.

- **Homebrew:**

      brew install --cask andrjucha7/tap/tokenvoice

- **Download:** get `TokenVoice-<version>.dmg` from
  [GitHub Releases](https://github.com/andrjucha7/TokenVoice/releases), open it and drag
  TokenVoice to Applications.

Open TokenVoice and follow the checklist. Updates come through **Check for Updates…** in the menu,
and the app checks once a day.

## Build from source

You need Xcode or the Command Line Tools (Swift 5.9 or later), [uv](https://docs.astral.sh/uv/) and Python 3.11 or later.

    uv sync --extra dev
    scripts/build_app.sh --install

`scripts/build_app.sh` is the one supported way to build the app: it fetches Sparkle (the update
framework, pinned by its SHA-256) and links it. A plain `swift build` in `app/` also compiles,
but that app has no updater. `CONTRIBUTING.md` has the tests and the rest.

## Privacy

TokenVoice collects nothing. It connects to two places: Hugging Face, to download the voice
model once, and GitHub, to check for updates. Details are in [`PRIVACY.md`](PRIVACY.md).

## Voice credits

- Speech synthesis: [Pocket TTS](https://huggingface.co/kyutai/pocket-tts-without-voice-cloning)
  by Kyutai (Manu Orsini, Simon Rouard, Gabriel De Marmiesse, Václav Volhejn, Neil Zeghidour,
  Alexandre Défossez). Model weights CC BY 4.0, code MIT.
- Voices Sarah, Nancy, Steven and David: speakers of the VCTK corpus (CSTR, University of
  Edinburgh), CC BY 4.0. The names are our own labels.
- Voice James: recorded by Alba MacKenna, CC BY 4.0.

The app shows the same credits under **General → Acknowledgements**.

## Contact

Questions, bugs and ideas: [open an issue](https://github.com/andrjucha7/TokenVoice/issues).

## License

MIT, see [`LICENSE`](LICENSE). The voice model and the voices keep their own licences (above).
