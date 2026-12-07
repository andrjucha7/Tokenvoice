# Privacy

TokenVoice collects nothing about you. There are no accounts, no telemetry, no usage analytics
and no crash reports. Reply text and the audio made from it never leave your Mac.

## What the app connects to

TokenVoice connects to two places, and to nothing else:

| Where | When | What it sends | What it gets |
|---|---|---|---|
| Hugging Face (`huggingface.co` and its download servers) | Once at setup, and when you add a language or run `tokenvoice models` | An ordinary download request for the model files | The Pocket TTS model and voice files from `kyutai/pocket-tts-without-voice-cloning`, at a pinned commit. Each file is checked against its pinned sha256 before it is used |
| GitHub (`github.com` and its download servers) | Once a day, and when you click **Check for Updates…** | An ordinary request for the update feed (`appcast.xml`). Sparkle's system profile is off, so no details about your Mac are sent | The update feed and, if you install an update, the new DMG. Each update is checked against the app's EdDSA public key |

Like every web request, these requests show your IP address to Hugging Face and GitHub. Their own
privacy policies apply to that.

A test (fitness #8, `tests/test_fitness.py::test_outbound_hosts_allowlisted`) fails the build if the
app's code names any other host.

## What stays on your Mac

In `~/Library/Application Support/TokenVoice`: the voice models, your settings (`config.toml`),
the recent replies of each session (at most 10 per session and 20 MB in all; idle sessions go
after 7 days) and the access token the local hooks use to reach the app. The app and its hooks talk
to each other on `127.0.0.1` only.

## Remote hosts

The source code holds remote-host capture (`tokenvoice remote`, `tokenvoice ssh`) for a later
version. It is off in the release. In a build from source it talks only to SSH hosts you register
yourself.

## Questions

[Open an issue](https://github.com/andrjucha7/TokenVoice/issues).
