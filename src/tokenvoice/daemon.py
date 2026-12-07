"""tokenvoiced: wires the real synth, audio output, store and jumper behind the server."""

from __future__ import annotations

import logging
import os
import subprocess
import threading
import time

from .client import data_dir, ensure_token, migrate_legacy_data, port
from .conductor import Conductor, ConfigChanged, Tick
from .config import ConfigWatcher
from . import integrations
from . import build
from .hosts import Hosts
from .models import Downloader, Models
from .player import Player, SoundDeviceOut
from .server import make_server
from .settings import SettingsFile
from .store import Store
from .synth import PocketSynth

log = logging.getLogger("tokenvoiced")


def exclude_from_time_machine(path) -> None:
    try:
        subprocess.run(["tmutil", "addexclusion", str(path)], capture_output=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("tmutil addexclusion failed: %s", exc)


def watch_parent(parent: int, getppid=os.getppid, exit=lambda: os._exit(0), sleep=time.sleep) -> None:
    """Exit once `parent` is gone (we get re-parented), so a crashed app leaves no orphan."""
    while True:
        if getppid() != parent:
            log.info("supervising app is gone; exiting")
            exit()
            return
        sleep(1.0)


def _apply(conductor, cfg, problems, now) -> None:
    for p in problems:
        log.warning("config problem: %s", p)
    conductor.handle(ConfigChanged(cfg, problems), now)


def start_config(conductor, watcher: ConfigWatcher, now: float) -> None:
    """Hand the conductor config.toml as it is at start."""
    _apply(conductor, *watcher.current, now)


def tick(conductor, watcher: ConfigWatcher, now: float) -> None:
    """One second of the daemon's clock: pass on a config edit, then tick the conductor."""
    if (changed := watcher.changed()) is not None:
        log.info("config.toml changed: %s", changed[0])
        _apply(conductor, *changed, now)
    conductor.handle(Tick(), now)


def _warm(synth, lang: str) -> None:
    log.info("loading the %s Pocket TTS model and voices…", lang)
    try:
        synth.warm(lang)
    except Exception as exc:
        log.error("the %s model failed to load: %s", lang, exc)


def start_models(models, synth) -> Downloader:
    """Warm the synth now for each required language that is here; meanwhile finish, in the
    background, what a past download left unfinished, so the server answers (and shows the
    progress) meanwhile. A fresh install downloads nothing until the onboarding chooses its
    languages (S24). Optional languages load on their first sentence."""
    required = [x for x, m in models.catalog.items() if m.required]

    def done(lang: str) -> None:
        synth.reset()  # drop the "isn't downloaded" error at once instead of after 30 s
        if lang in required:
            _warm(synth, lang)

    downloader = Downloader(models, on_done=done, on_removed=synth.unload)
    for lang in required:
        if downloader.phase(lang) == "present":
            _warm(synth, lang)
    if downloader.resume():
        log.info("downloading voice models: %s", ", ".join(
            x for x in models.catalog if downloader.phase(x) == "downloading"))
    return downloader


def refresh_integrations(ig: integrations.Integrations, environ=os.environ) -> None:
    """Under the app's supervisor (an app update just shipped new adapters), bring outdated
    adapter copies up to date (D19). A CLI-started daemon leaves them alone."""
    if environ.get("TOKENVOICE_SUPERVISED") != "1":
        return
    try:
        report = ig.refresh()
    except Exception as exc:
        log.warning("adapter refresh failed: %s", exc)
        return
    for what, path in report.changed:
        log.info("%s: %s", what, path)
    for path, why in report.skipped:
        log.warning("adapter refresh skipped %s: %s", path, why)


def make_hosts(root) -> Hosts | None:
    """The remote hosts registered on this Mac, in a dev build. A release reads no hosts.json
    (S19): a host token is then refused like any wrong token, and `/state` lists no hosts."""
    return Hosts(root / "hosts.json") if build.REMOTE_HOSTS else None


def make_jumper():
    try:
        from .jumper import default_jumper
    except ImportError:
        return None
    return default_jumper()


def serve() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    root = data_dir()
    if not os.environ.get("TOKENVOICE_HOME") and migrate_legacy_data(root):
        log.info("moved the old AgentVoice data to %s", root)
    root.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=exclude_from_time_machine, args=(root,), name="tmutil", daemon=True).start()
    token = ensure_token()
    ig = integrations.for_user(data=root)
    refresh_integrations(ig)

    models = Models(root / "models")
    synth = PocketSynth(models=models)
    downloader = start_models(models, synth)
    player = Player(synth, SoundDeviceOut())
    store = Store(root)
    store.prune(time.time())
    conductor = Conductor(player, store, SettingsFile(root), make_jumper(),
                          installed=lambda lang: downloader.phase(lang) == "present")
    watcher = ConfigWatcher(root / "config.toml")
    start_config(conductor, watcher, time.time())

    def ticker():
        while True:
            time.sleep(1.0)
            tick(conductor, watcher, time.time())

    threading.Thread(target=ticker, name="tick", daemon=True).start()
    if os.environ.get("TOKENVOICE_SUPERVISED") == "1":
        threading.Thread(target=watch_parent, args=(os.getppid(),), name="parent", daemon=True).start()
    httpd = make_server(conductor, token, port(), hosts=make_hosts(root),
                        downloader=downloader, integrations=ig)
    log.info("tokenvoiced listening on 127.0.0.1:%d (%s)", port(), synth.status())
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        player.close()
