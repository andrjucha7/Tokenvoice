import pytest

from tokenvoice.textprep import detect_lang, prepare, title_of


def test_code_blocks_are_skipped_silently():
    p = prepare("Here is the fix.\n\n```python\nprint('x')\n```\n\nThat's it.")
    assert p.sentences == ["Here is the fix.", "That's it."]


def test_unterminated_fence_drops_the_rest():
    assert prepare("Look:\n```\ncode forever").sentences == ["Look:"]


@pytest.mark.parametrize(
    "md, expected",
    [
        ("# Summary", ["Summary."]),
        ("- one\n- two", ["one.", "two."]),
        ("1. first\n2) second", ["first.", "second."]),
        ("Use `tokenvoice run` now.", ["Use tokenvoice run now."]),
        ("See [the docs](https://x.y/z).", ["See the docs."]),
        ("Go to https://example.com now.", ["Go to link now."]),
        ("**bold** and _it_ and ~~gone~~.", ["bold and it and gone."]),
        ("| a | b |\n|---|---|\n| 1 | 2 |", ["a, b.", "1, 2."]),
        ("> quoted", ["quoted."]),
        ("---", []),
        ("", []),
        ("   \n\n", []),
    ],
)
def test_markdown_to_sentences(md, expected):
    assert prepare(md).sentences == expected


def test_sentences_are_split_and_long_ones_chopped():
    p = prepare("One. Two! Three? " + "word " * 100)
    assert p.sentences[:3] == ["One.", "Two!", "Three?"]
    assert all(len(s) <= 280 for s in p.sentences)


def test_title_prefers_first_heading():
    assert title_of("intro text\n## Fixed the wrapper\nmore") == "Fixed the wrapper"


def test_title_falls_back_to_eight_words():
    md = "I changed the focus filter so it handles split escape sequences correctly."
    assert title_of(md) == "I changed the focus filter so it handles…"


def test_title_ignores_code():
    assert title_of("```\nsecret code\n```\nDone now.") == "Done now."


@pytest.mark.parametrize(
    "text, lang",
    [
        # English
        ("I fixed the bug and the tests pass now. It was in the wrapper.", "en"),
        ("Done. The build is green and I pushed the branch.", "en"),
        ("I renamed the Fehlerbehandlung module, and the tests for it pass now.", "en"),
        ("Done, the wrapper now says merci, gracias and danke.", "en"),
        ("See https://example.com/docs for the details; the `--force` flag is not needed.", "en"),
        # German
        ("Ich habe den Fehler behoben und die Tests laufen jetzt. Es war im Wrapper.", "de"),
        ("Das ist nicht so einfach, aber wir können es versuchen.", "de"),
        ("Der Build ist grün, und ich habe den Branch gepusht.", "de"),
        ("Ich habe den Commit gemacht und den Pull Request auf GitHub geöffnet, siehe https://github.com/x/y.", "de"),
        ("Fertig. Der `npm test` Lauf ist durch und alle Checks sind grün, auch der Linter.", "de"),
        # Spanish
        ("He arreglado el error y las pruebas ya pasan. Estaba en el wrapper.", "es"),
        ("¿Quieres que lo pruebe también con la otra configuración?", "es"),
        ("El build está en verde y ya hice push de la rama.", "es"),
        ("Hice el commit y abrí el pull request en GitHub, mira https://github.com/x/y para los detalles.", "es"),
        ("Listo. El comando `npm test` pasa y todos los checks están en verde, también el linter.", "es"),
        ("He corregido el error en la función.", "es"),  # short: shares de/en/la with French
        ("La función devuelve el valor correcto.", "es"),
        ("Así sonarán las respuestas de tus agentes.", "es"),  # conductor.TEST_SENTENCES["es"]
        # French
        ("J'ai corrigé le bug et les tests passent maintenant. C'était dans le wrapper.", "fr"),
        ("Est-ce que tu veux que je le teste aussi avec la configuration?", "fr"),
        ("Le build est vert et j'ai poussé la branche.", "fr"),
        ("J'ai fait le commit et ouvert la pull request sur GitHub, voir https://github.com/x/y pour les détails.", "fr"),
        ("C'est fait. La commande `npm test` passe et tous les checks sont verts, avec le linter aussi.", "fr"),
        # Nothing to go on
        ("", "en"),
        ("OK.", "en"),
    ],
)
def test_language_detection(text, lang):
    assert detect_lang(text) == lang


@pytest.mark.parametrize("text", ["OK.", "Merci!", "Ja.", "", "✅ Fertig: `make test`"])
@pytest.mark.parametrize("fallback", ["de", "es", "fr"])
def test_unclear_replies_keep_the_fallback_language(text, fallback):
    assert detect_lang(text, fallback=fallback) == fallback
    assert prepare(text, fallback=fallback).lang == fallback


def test_a_clear_reply_ignores_the_fallback():
    assert detect_lang("Ich habe den Fehler behoben und die Tests laufen jetzt.", fallback="fr") == "de"


@pytest.mark.parametrize(
    "md, sentence",
    [
        ("See https://example.com for the details.", "See link for the details."),
        ("Siehe https://example.com für die Details, das ist alles.", "Siehe Link für die Details, das ist alles."),
        ("Mira https://example.com para ver los detalles, es todo.", "Mira enlace para ver los detalles, es todo."),
        ("Voir https://example.com pour les détails, c'est tout et le reste est là.",
         "Voir lien pour les détails, c'est tout et le reste est là."),
    ],
)
def test_a_bare_url_is_read_as_link_in_the_replys_language(md, sentence):
    assert prepare(md).sentences == [sentence]


def test_language_ignores_code():
    md = "Ich habe es so gelöst, wie du es wolltest.\n```\nthe and of is to in it\nthe and of\n```"
    assert prepare(md).lang == "de"
