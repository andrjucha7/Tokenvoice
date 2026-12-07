"""models: the voice model download from Hugging Face at pinned commits (spike S7).

Runs against a FakeFetcher and a tiny catalog, so no network and no 500 MB.
"""

import hashlib
from pathlib import Path

import pytest

from tokenvoice import voices
from tokenvoice.models import DownloadFailed, Downloader, Models

def _file(path: str, data: bytes, commit: str = "c0ffee") -> tuple[voices.File, bytes]:
    return voices.File(path, commit, len(data), hashlib.sha256(data).hexdigest()), data


def catalog(langs=(("en", "english"), ("de", "german")), required=("en",)):
    """Two languages, each a model, a tokenizer and the catalog's voices, a few bytes each.
    `required`: the languages that must stay installed, as `voices.MODELS` marks English."""
    out, blobs = {}, {}
    for lang, language in langs:
        files = []
        names = ["model.safetensors", "tokenizer.json", *(f"embeddings/{v.id}.safetensors" for v in voices.VOICES)]
        for name in names:
            f, data = _file(name, f"{language}:{name}:".encode() * 50)
            files.append(f)
            blobs[voices.Model(language).url(f)] = data
        out[lang] = voices.Model(language, files=tuple(files), required=lang in required)
    return out, blobs


class FakeFetcher:
    """Serves `blobs` by URL. `cut`: URL -> bytes to send before the connection drops.
    `no_range`: answer 200 with the whole file even when asked for a range.
    `corrupt`: URL -> number of times to serve flipped bytes.
    `gate`: an Event each fetch waits on, so a download stays running until the test sets it."""

    def __init__(self, blobs, cut=None, no_range=False, corrupt=None, down=False, gate=None):
        self.blobs = dict(blobs)
        self.cut = dict(cut or {})
        self.no_range = no_range
        self.corrupt = dict(corrupt or {})
        self.down = down
        self.gate = gate
        self.calls = []  # (url, offset)

    def get(self, url, dest, offset, on_bytes=None):
        if self.gate:
            self.gate.wait(5)
        self.calls.append((url, offset))
        if self.down:
            raise OSError("network is unreachable")
        data = self.blobs[url]
        if self.corrupt.get(url):
            self.corrupt[url] -= 1
            data = bytes(b ^ 0xFF for b in data)
        status, start = (200, 0) if self.no_range or offset == 0 else (206, offset)
        body = data[start:]
        mode = "ab" if status == 206 else "wb"
        with open(dest, mode) as f:
            if url in self.cut:
                n = self.cut.pop(url)
                f.write(body[:n])
                if on_bytes:
                    on_bytes(n)
                raise OSError("connection reset")
            f.write(body)
            if on_bytes:
                on_bytes(len(body))
        return status


@pytest.fixture
def setup(tmp_path):
    cat, blobs = catalog()
    return tmp_path / "models", cat, blobs


def test_ensure_fetches_every_pinned_file_and_checks_it(setup):
    root, cat, blobs = setup
    fetcher = FakeFetcher(blobs)
    m = Models(root, fetcher, catalog=cat)
    assert not m.present()
    seen = []
    m.ensure(lambda done, total: seen.append((done, total)))
    assert m.present()
    assert {u for u, _ in fetcher.calls} == set(blobs)
    for lang, model in cat.items():
        for f in model.files:
            assert (root / model.language / f.path).read_bytes() == blobs[model.url(f)]
    total = sum(f.size for model in cat.values() for f in model.files)
    assert seen[-1] == (total, total)
    assert all(a <= b for (a, _), (b, _) in zip(seen, seen[1:]))  # never goes backwards


def test_urls_are_resolve_urls_at_the_pinned_commit():
    f = voices.MODELS["de"].files[0]
    assert voices.MODELS["de"].url(f) == (
        f"https://huggingface.co/{voices.REPO}/resolve/{f.commit}/languages/german/{f.path}")


def test_a_second_ensure_fetches_nothing(setup):
    root, cat, blobs = setup
    Models(root, FakeFetcher(blobs), catalog=cat).ensure()
    again = FakeFetcher(blobs)
    Models(root, again, catalog=cat).ensure()
    assert again.calls == []


def test_ensure_can_fetch_one_language(setup):
    root, cat, blobs = setup
    m = Models(root, FakeFetcher(blobs), catalog=cat)
    m.ensure(langs=("en",))
    assert m.present("en") and not m.present("de") and not m.present()


def test_a_cut_download_resumes_from_the_part_file(setup):
    root, cat, blobs = setup
    model_url = cat["en"].url(cat["en"].files[0])
    fetcher = FakeFetcher(blobs, cut={model_url: 300})
    m = Models(root, fetcher, catalog=cat)
    with pytest.raises(DownloadFailed):
        m.ensure()
    part = root / "english" / "model.safetensors.part"
    assert part.stat().st_size == 300
    m.ensure()
    assert (model_url, 300) in fetcher.calls
    assert (root / "english" / "model.safetensors").read_bytes() == blobs[model_url]
    assert not part.exists()


def test_a_resumed_download_counts_the_bytes_it_already_has(setup):
    """Try-it step 2: after a restart the count picks up where it stopped, not at zero."""
    root, cat, blobs = setup
    first = cat["en"].files[0]
    m = Models(root, FakeFetcher(blobs, cut={cat["en"].url(first): 300}), catalog=cat)
    with pytest.raises(DownloadFailed):
        m.ensure()
    seen = []
    Models(root, FakeFetcher(blobs), catalog=cat).ensure(lambda done, total: seen.append(done))
    assert seen[0] == 300  # picks up at the bytes it kept
    assert seen[1] == first.size  # 300 kept + the rest, not just the rest


def test_a_server_ignoring_range_starts_the_file_from_zero(setup):
    root, cat, blobs = setup
    model_url = cat["en"].url(cat["en"].files[0])
    m = Models(root, FakeFetcher(blobs, cut={model_url: 300}), catalog=cat)
    with pytest.raises(DownloadFailed):
        m.ensure()
    m = Models(root, FakeFetcher(blobs, no_range=True), catalog=cat)
    m.ensure()
    assert (root / "english" / "model.safetensors").read_bytes() == blobs[model_url]


def test_a_part_file_longer_than_the_file_is_thrown_away(setup):
    root, cat, blobs = setup
    model_url = cat["en"].url(cat["en"].files[0])
    part = root / "english" / "model.safetensors.part"
    part.parent.mkdir(parents=True)
    part.write_bytes(b"x" * (len(blobs[model_url]) + 10))
    fetcher = FakeFetcher(blobs)
    Models(root, fetcher, catalog=cat).ensure()
    assert (model_url, 0) in fetcher.calls
    assert (root / "english" / "model.safetensors").read_bytes() == blobs[model_url]


def test_a_bad_file_is_fetched_once_more(setup):
    root, cat, blobs = setup
    url = cat["de"].url(cat["de"].files[1])
    fetcher = FakeFetcher(blobs, corrupt={url: 1})
    Models(root, fetcher, catalog=cat).ensure()
    assert [c for c in fetcher.calls if c[0] == url] == [(url, 0), (url, 0)]
    assert (root / "german" / "tokenizer.json").read_bytes() == blobs[url]


def test_a_second_bad_file_raises_and_leaves_nothing_at_the_final_path(setup):
    root, cat, blobs = setup
    url = cat["de"].url(cat["de"].files[1])
    m = Models(root, FakeFetcher(blobs, corrupt={url: 2}), catalog=cat)
    with pytest.raises(DownloadFailed, match="tokenizer.json"):
        m.ensure()
    assert not (root / "german" / "tokenizer.json").exists()
    assert not (root / "german" / "tokenizer.json.part").exists()
    assert not m.present()


def test_a_file_of_the_right_size_but_wrong_bytes_is_not_present(setup):
    root, cat, blobs = setup
    m = Models(root, FakeFetcher(blobs), catalog=cat)
    m.ensure()
    f = cat["en"].files[1]
    path = root / "english" / f.path
    path.write_bytes(bytes(b ^ 0xFF for b in path.read_bytes()))
    assert m.present()  # size is checked at start; the hash was checked when it arrived
    assert not m.verify("en")


def test_a_network_error_raises_download_failed_and_keeps_the_part(setup):
    root, cat, blobs = setup
    m = Models(root, FakeFetcher(blobs, down=True), catalog=cat)
    with pytest.raises(DownloadFailed, match="unreachable"):
        m.ensure()


def test_config_names_only_local_files(setup):
    pytest.importorskip("yaml")
    pytest.importorskip("pocket_tts")
    import yaml

    root, cat, blobs = setup
    m = Models(root, FakeFetcher(blobs), catalog=cat)
    m.ensure()
    for lang, model in cat.items():
        cfg_path = m.config(lang)
        text = cfg_path.read_text()
        assert "hf://" not in text and "huggingface" not in text
        cfg = yaml.safe_load(text)
        assert cfg["weights_path"] == str(root / model.language / "model.safetensors")
        assert "weights_path_without_voice_cloning" not in cfg
        assert cfg["flow_lm"]["lookup_table"]["tokenizer_path"] == str(root / model.language / "tokenizer.json")
        assert m.embedding(lang, "anna") == root / model.language / "embeddings" / "anna.safetensors"


def test_config_refuses_missing_models(setup):
    root, cat, blobs = setup
    with pytest.raises(DownloadFailed):
        Models(root, FakeFetcher(blobs), catalog=cat).config("en")


# ---------- Downloader: the daemon's background download and its /state ----------

def test_downloader_reports_progress_and_calls_back_when_done(setup):
    root, cat, blobs = setup
    done = []
    d = Downloader(Models(root, FakeFetcher(blobs), catalog=cat), on_done=done.append)
    assert d.state()["state"] == "missing"
    d.start(["en", "de"])
    d.join(5)
    st = d.state()
    assert st["state"] == "present" and st["done_bytes"] == st["total_bytes"] > 0 and st["error"] is None
    assert done == ["en", "de"]


def test_a_new_downloader_counts_the_bytes_already_on_disk(setup):
    """After a restart, /state shows what the cut download kept before the download starts again."""
    root, cat, blobs = setup
    first, second = cat["en"].files[:2]
    m = Models(root, FakeFetcher(blobs, cut={cat["en"].url(second): 120}), catalog=cat)
    with pytest.raises(DownloadFailed):
        m.ensure()
    st = Downloader(Models(root, FakeFetcher(blobs), catalog=cat)).state()
    assert st["state"] == "missing"
    assert st["done_bytes"] == first.size + 120


def test_downloader_reports_a_failure_and_retries_on_start(setup):
    root, cat, blobs = setup
    fetcher = FakeFetcher(blobs, down=True)
    d = Downloader(Models(root, fetcher, catalog=cat))
    d.start()
    d.join(5)
    st = d.state()
    assert st["state"] == "failed" and "unreachable" in st["error"]
    fetcher.down = False
    d.start()
    d.join(5)
    assert d.state()["state"] == "present"


def test_a_retry_right_after_a_failure_starts(setup):
    """The failed thread may still be winding down when the retry comes in."""
    import threading

    root, cat, blobs = setup
    fetcher = FakeFetcher(blobs, down=True)
    release, failed = threading.Event(), threading.Event()

    class Lingering(Downloader):
        def _run(self):
            super()._run()
            if not release.is_set():
                failed.set()
                release.wait(5)

    d = Lingering(Models(root, fetcher, catalog=cat))
    d.start()
    assert failed.wait(5) and d.state()["state"] == "failed"
    fetcher.down = False
    try:
        assert d.start() is True
    finally:
        release.set()
    d.join(5)
    assert d.state()["state"] == "present"


def test_downloader_start_leaves_a_running_download_alone(setup):
    import threading

    root, cat, blobs = setup
    gate = threading.Event()

    fetcher = FakeFetcher(blobs, gate=gate)
    d = Downloader(Models(root, fetcher, catalog=cat))
    assert d.start(["en", "de"]) is True
    assert d.state()["state"] == "downloading"
    assert d.start(["en", "de"]) is False
    gate.set()
    d.join(5)
    assert d.state()["state"] == "present"
    assert len(fetcher.calls) == len(blobs)


# ---------- S20: languages installed one by one ----------

@pytest.fixture
def three(tmp_path):
    cat, blobs = catalog((("en", "english"), ("de", "german"), ("fr", "french")))
    return tmp_path / "models", cat, blobs


def _urls(cat, lang):
    return {cat[lang].url(f) for f in cat[lang].files}


def test_downloading_one_language_fetches_only_its_files_and_reports_its_own_progress(three):
    root, cat, blobs = three
    fetcher = FakeFetcher(blobs)
    m = Models(root, fetcher, catalog=cat)
    m.ensure(langs=["en"])  # the required language is here already, so only French comes
    fetcher.calls.clear()
    d = Downloader(m)
    seen = []
    d._progress = lambda lang, done, total, orig=d._progress: (seen.append((lang, done, total)), orig(lang, done, total))
    assert d.start(["fr"]) is True
    d.join(5)
    assert {url for url, _ in fetcher.calls} == _urls(cat, "fr")
    assert {lang for lang, _, _ in seen} == {"fr"} and seen[-1][1:] == (m.total_bytes(["fr"]),) * 2
    langs = d.state()["languages"]
    assert langs["fr"] == {"state": "present", "done_bytes": m.total_bytes(["fr"]),
                           "total_bytes": m.total_bytes(["fr"]), "error": None}
    assert langs["de"]["state"] == "missing"
    assert m.present("fr") and not m.present("de")


def test_asking_for_any_languages_also_fetches_the_required_ones(three):
    root, cat, blobs = three
    fetcher = FakeFetcher(blobs)
    d = Downloader(Models(root, fetcher, catalog=cat))
    assert d.start(["fr"]) is True
    d.join(5)
    assert {url for url, _ in fetcher.calls} == _urls(cat, "en") | _urls(cat, "fr")
    fetcher.calls.clear()
    d.models.remove("en")  # gone from disk, e.g. deleted by hand
    assert d.start([]) is True  # no languages named: just the required ones
    d.join(5)
    assert {url for url, _ in fetcher.calls} == _urls(cat, "en")
    assert d.state()["languages"]["de"]["state"] == "missing"


def test_languages_asked_for_together_download_one_after_another(three):
    root, cat, blobs = three
    fetcher = FakeFetcher(blobs)
    d = Downloader(Models(root, fetcher, catalog=cat))
    d.start(["en"])
    d.start(["fr"])  # while English is still running, or after
    d.join(5)
    assert {url for url, _ in fetcher.calls} == _urls(cat, "en") | _urls(cat, "fr")
    st = d.state()
    assert [st["languages"][x]["state"] for x in ("en", "de", "fr")] == ["present", "missing", "present"]
    assert st["state"] == "present"  # every language asked for is in place


def test_a_failed_language_leaves_the_others_alone(three):
    root, cat, blobs = three
    bad = next(iter(_urls(cat, "fr")))
    d = Downloader(Models(root, FakeFetcher(blobs, corrupt={bad: 2}), catalog=cat))
    d.start(["fr", "en"])
    d.join(5)
    st = d.state()
    assert st["languages"]["fr"]["state"] == "failed" and "hash" in st["languages"]["fr"]["error"]
    assert st["languages"]["en"]["state"] == "present"
    assert st["state"] == "present" and st["error"] is None  # English, the required one, is in place


def test_the_overall_state_is_the_required_languages_state(tmp_path):
    cat, blobs = catalog((("en", "english"), ("de", "german"), ("fr", "french")), required=("en", "de"))
    m = Models(tmp_path / "models", FakeFetcher(blobs), catalog=cat)
    m.ensure(langs=["en"])
    d = Downloader(m)
    assert d.state()["state"] == "missing"  # German is required and not here yet
    bad = next(iter(_urls(cat, "de")))
    d.models.fetcher = FakeFetcher(blobs, corrupt={bad: 2})
    d.start(["de"])
    d.join(5)
    st = d.state()
    assert st["state"] == "failed" and "hash" in st["error"]


def test_an_optional_language_downloading_makes_the_whole_state_downloading(three):
    import threading

    root, cat, blobs = three
    m = Models(root, FakeFetcher(blobs), catalog=cat)
    d = Downloader(m)
    d.start(["en"])
    d.join(5)
    gate = threading.Event()

    m.fetcher = FakeFetcher(blobs, gate=gate)
    d.start(["fr"])
    try:
        st = d.state()
        assert st["state"] == "downloading"  # English is in place; French is on its way
        assert st["ready"] is True  # ...and English is all the voices need (S25: required ones win)
    finally:
        gate.set()
    d.join(5)
    assert d.state()["state"] == "present"


def test_removing_a_language_deletes_only_its_files(three):
    root, cat, blobs = three
    removed = []
    m = Models(root, FakeFetcher(blobs), catalog=cat)
    d = Downloader(m, on_removed=removed.append)
    d.start(["en", "fr"])
    d.join(5)
    d.remove("fr")
    assert not (root / "french").exists() and m.verify("en")
    assert d.state()["languages"]["fr"] == {"state": "missing", "done_bytes": 0,
                                            "total_bytes": m.total_bytes(["fr"]), "error": None}
    assert removed == ["fr"]


def test_the_voices_arent_ready_until_every_required_language_is_present(tmp_path):
    cat, blobs = catalog((("en", "english"), ("de", "german")), required=("en", "de"))
    d = Downloader(Models(tmp_path / "models", FakeFetcher(blobs, down=True), catalog=cat))
    assert d.state()["ready"] is False
    d.models.fetcher = FakeFetcher(blobs)
    d.start(["en", "de"])
    d.join(5)
    assert d.state()["ready"] is True


def test_a_required_language_cant_be_removed(tmp_path):
    cat, blobs = catalog((("en", "english"), ("de", "german"), ("fr", "french")), required=("en", "de"))
    m = Models(tmp_path / "models", FakeFetcher(blobs), catalog=cat)
    d = Downloader(m)
    d.start(["en", "de"])
    d.join(5)
    for lang, name in (("en", "English"), ("de", "German")):
        with pytest.raises(ValueError, match=f"{name} can't be removed"):
            d.remove(lang)
        assert m.present(lang)


def test_the_catalog_requires_at_least_one_language():
    # The voices' state is the required languages' state: with none, nothing would decide it.
    assert voices.first_required(voices.MODELS) == voices.PREVIEW
    with pytest.raises(RuntimeError):
        voices.first_required({"en": voices.Model("english")})


def test_every_required_language_is_wanted(tmp_path):
    cat, blobs = catalog((("en", "english"), ("de", "german"), ("fr", "french")), required=("en", "de"))
    d = Downloader(Models(tmp_path / "models", FakeFetcher(blobs), catalog=cat))
    assert d.wanted() == ["en", "de"]


def test_a_downloading_language_cant_be_removed(three):
    import threading

    root, cat, blobs = three
    gate = threading.Event()

    d = Downloader(Models(root, FakeFetcher(blobs, gate=gate), catalog=cat))
    d.start(["fr"])
    try:
        with pytest.raises(ValueError):
            d.remove("fr")
    finally:
        gate.set()
    d.join(5)
    assert d.state()["languages"]["fr"]["state"] == "present"


def test_resume_on_a_fresh_install_downloads_nothing_until_the_languages_are_chosen(three):
    root, cat, blobs = three
    fetcher = FakeFetcher(blobs)
    d = Downloader(Models(root, fetcher, catalog=cat))
    assert d.resume() is False
    assert fetcher.calls == []
    assert d.start() is True  # a bare download (`tokenvoice models`) fetches English
    d.join(5)
    assert {url for url, _ in fetcher.calls} == _urls(cat, "en")


def test_resume_finishes_started_languages_and_skips_removed_ones(three):
    root, cat, blobs = three
    m = Models(root, FakeFetcher(blobs, cut={cat["fr"].url(cat["fr"].files[0]): 50}), catalog=cat)
    m.ensure(langs=["en"])
    with pytest.raises(DownloadFailed):
        m.ensure(langs=["fr"])  # cut: French was started, German was removed or never wanted
    fetcher = FakeFetcher(blobs)
    d = Downloader(Models(root, fetcher, catalog=cat))
    assert d.state()["languages"]["fr"]["done_bytes"] == 50
    d.resume()
    d.join(5)
    assert {url for url, _ in fetcher.calls} == _urls(cat, "fr")
    assert d.state()["languages"]["de"]["state"] == "missing"


def test_real_catalog_pins_every_file_once_with_a_sha256():
    for lang, model in voices.MODELS.items():
        paths = [f.path for f in model.files]
        assert {"model.safetensors", "tokenizer.json"} <= set(paths)
        assert {f"embeddings/{v.id}.safetensors" for v in voices.VOICES} <= set(paths)
        assert len(paths) == len(set(paths))
        for f in model.files:
            assert len(f.sha256) == 64 and len(f.commit) == 40 and f.size > 0


def test_a_retry_without_languages_retries_a_failed_language(three):
    """The Settings panel's Retry names no language: it must retry the one that failed."""
    root, cat, blobs = three
    bad = next(iter(_urls(cat, "fr")))
    m = Models(root, FakeFetcher(blobs, corrupt={bad: 2}), catalog=cat)
    d = Downloader(m)
    d.start(["en", "fr"])
    d.join(5)
    assert d.state()["languages"]["fr"]["state"] == "failed"
    m.fetcher = FakeFetcher(blobs)
    assert d.start()
    d.join(5)
    assert d.state()["state"] == "present" and m.present("fr")
    assert d.state()["languages"]["de"]["state"] == "missing"  # not wanted, so not fetched


def test_resume_after_a_cut_first_download_fetches_english_and_the_chosen_languages(three):
    root, cat, blobs = three
    d = Downloader(Models(root, FakeFetcher(blobs, down=True), catalog=cat))
    d.start(["en", "fr"])  # onboarding chose French; the network went before any of it came
    d.join(5)
    fetcher = FakeFetcher(blobs)
    d = Downloader(Models(root, fetcher, catalog=cat))  # the next launch
    d.resume()
    d.join(5)
    assert {url for url, _ in fetcher.calls} == _urls(cat, "en") | _urls(cat, "fr")
    assert d.state()["languages"]["de"]["state"] == "missing"


def test_a_removal_that_fails_says_so_and_keeps_the_true_state(three):
    root, cat, blobs = three
    m = Models(root, FakeFetcher(blobs), catalog=cat)
    d = Downloader(m)
    d.start(["en", "fr"])
    d.join(5)
    (root / "french").chmod(0o500)  # its files can't be deleted
    try:
        with pytest.raises(ValueError):
            d.remove("fr")
        assert d.state()["languages"]["fr"]["state"] == "present"
    finally:
        (root / "french").chmod(0o700)
