"""The voice catalog: exactly the five Pocket TTS voices we may ship, and their credits."""

import pytest

from tokenvoice import voices


def test_catalog_is_exactly_the_five_voices():
    assert [v.id for v in voices.VOICES] == ["jane", "anna", "alba", "charles", "michael"]


def test_get_returns_the_voice_and_rejects_unknown_ids():
    assert voices.get("jane").name == "Sarah"
    with pytest.raises(KeyError):
        voices.get("cosette")


@pytest.mark.parametrize("lang", ["en", "de", "es", "fr"])
def test_default_is_jane_until_s10(lang):
    assert voices.default_for(lang).id == "jane"


def test_one_model_per_language():
    assert {k: m.language for k, m in voices.MODELS.items()} == {
        "en": "english", "de": "german", "es": "spanish", "fr": "french"}


@pytest.mark.parametrize("lang", ["en", "de", "es", "fr"])
def test_every_model_ships_every_catalog_voice(lang):
    paths = {f.path for f in voices.MODELS[lang].files}
    assert {f"embeddings/{v.id}.safetensors" for v in voices.VOICES} <= paths
    assert {"model.safetensors", "tokenizer.json"} <= paths


def test_acknowledgements_credit_every_source_and_license():
    text = voices.acknowledgements()
    assert "Kyutai" in text and "CC BY 4.0" in text
    for author in ["Orsini", "Rouard", "De Marmiesse", "Volhejn", "Zeghidour", "Défossez"]:
        assert author in text
    assert "VCTK" in text and "CSTR, University of Edinburgh" in text
    vctk_line = next(line for line in text.splitlines() if "VCTK" in line)
    for name in ["Sarah", "Nancy", "Steven", "David"]:
        assert name in vctk_line
    assert "Voice James: recorded by Alba MacKenna" in text
