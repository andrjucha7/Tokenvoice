"""Markdown reply → speakable sentences, a short title and a language.

Pure stdlib; never raises.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MAX_SENTENCE_CHARS = 280
TITLE_WORDS = 8

_FENCE = re.compile(r"^[ \t]*(```|~~~).*?(?:^[ \t]*\1[^\n]*$|\Z)", re.S | re.M)
_INLINE_CODE = re.compile(r"`([^`]*)`")
_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_URL = re.compile(r"https?://[^\s)>\]]+")
_EMPHASIS = re.compile(r"(\*\*|__|~~|\*|(?<!\w)_(?=\S)|(?<=\S)_(?!\w))")
_TABLE_RULE = re.compile(r"\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?")
_HR = re.compile(r"[-*_]{3,}")
_HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$", re.M)
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")
_WORD = re.compile(r"[^\W\d_]+")

_EN = set(
    "the and is are was were be been to of in that it this for with on as at by from "
    "you we i not but have has had will would can could should there their they what "
    "which when if or an so do does did now just all also than then".split()
)
_DE = set(
    "der die das und ist sind war waren sein zu den dem des ein eine einen einem nicht "
    "mit auf für von im in ich du wir sie es auch noch nur aber oder wenn dass wie was "
    "hat habe haben wird werden kann können jetzt so schon sehr bei aus nach".split()
)
_ES = set(
    "el la los las de del que y en un una es son está están por con no para su al lo como "
    "más pero ya o este esta esto sí porque entre cuando muy sin sobre también hay donde "
    "todo nos yo otra otro ahora ser fue puede hacer".split()
)
_FR = set(
    "le la les de des du un une et est en que qui dans pour pas sur au aux avec ce cette il "
    "elle nous vous ils sont ne se sa son ses plus par mais ou on été être avoir fait je tu "
    "c l j qu ai aussi maintenant tout".split()
)
_STOPWORDS = {"en": _EN, "de": _DE, "es": _ES, "fr": _FR}
_LETTERS = {"de": "äöüß", "es": "ñ¿¡áíóú", "fr": "çœèêëàùâîôû"}
_LINK_WORD = {"en": "link", "de": "Link", "es": "enlace", "fr": "lien"}


@dataclass(frozen=True)
class Prepared:
    sentences: list[str]
    title: str
    lang: str  # "en" | "de" | "es" | "fr"


def prepare(markdown: str, fallback: str = "en") -> Prepared:
    """`fallback` is the language an unclear reply keeps: its session's language."""
    markdown = markdown or ""
    prose = strip_code(markdown)
    lang = detect_lang(prose, fallback)
    return Prepared(
        sentences=split_sentences(clean_markdown(prose, lang)),
        title=title_of(markdown),
        lang=lang,
    )


def strip_code(md: str) -> str:
    return _FENCE.sub("", md)


def clean_markdown(md: str, lang: str = "en") -> str:
    """Strip markdown syntax that sounds bad when read aloud. Code fences must be gone already.
    A bare URL is read as the word "link" in `lang`."""
    text = _INLINE_CODE.sub(r"\1", md)
    text = _IMAGE.sub(r"\1", text)
    text = _LINK.sub(r"\1", text)
    text = _URL.sub(_LINK_WORD.get(lang, _LINK_WORD["en"]), text)

    lines: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or _TABLE_RULE.fullmatch(line) or _HR.fullmatch(line):
            continue
        if line.startswith("|"):
            line = ", ".join(c.strip() for c in line.strip("|").split("|") if c.strip())
        line = re.sub(r"^#{1,6}\s*", "", line)
        line = re.sub(r"^>\s?", "", line)
        line = re.sub(r"^([-+*•]|\d+[.)])\s+", "", line)
        line = _EMPHASIS.sub("", line).strip()
        if not line:
            continue
        # Headings and bullets rarely end in punctuation; add a stop so the voice pauses.
        if line[-1] not in ".!?:;,…":
            line += "."
        lines.append(line)
    return "\n".join(lines)


def split_sentences(text: str, max_chars: int = MAX_SENTENCE_CHARS) -> list[str]:
    out: list[str] = []
    for line in text.splitlines():
        for sent in _SENTENCE_END.split(line):
            sent = sent.strip()
            if sent:
                out.extend(_chop(sent, max_chars))
    return out


def _chop(sent: str, max_chars: int) -> list[str]:
    if len(sent) <= max_chars:
        return [sent]
    parts: list[str] = []
    cur = ""
    for piece in sent.split():
        if cur and len(cur) + 1 + len(piece) > max_chars:
            parts.append(cur)
            cur = piece
        else:
            cur = f"{cur} {piece}" if cur else piece
    if cur:
        parts.append(cur)
    return parts


def title_of(markdown: str) -> str:
    prose = strip_code(markdown or "")
    m = _HEADING.search(prose)
    if m:
        return _EMPHASIS.sub("", _INLINE_CODE.sub(r"\1", m.group(1))).strip()
    sentences = split_sentences(clean_markdown(prose))
    if not sentences:
        return ""
    words = " ".join(sentences).split()
    if len(words) <= TITLE_WORDS:
        return " ".join(words)
    return " ".join(words[:TITLE_WORDS]).rstrip(",.;:") + "…"


def detect_lang(text: str, fallback: str = "en") -> str:
    """Stopwords (and letters only one language uses) over the whole reply. A language wins
    only with at least two signals and two more than any other, so a few foreign words don't
    change a reply's language; anything less clear keeps `fallback`."""
    text = text or ""
    words = _WORD.findall(text.lower())
    score = {lang: sum(w in stop for w in words) for lang, stop in _STOPWORDS.items()}
    for lang, letters in _LETTERS.items():
        score[lang] += any(ch in text for ch in letters)
    (lang, first), (_, second) = sorted(score.items(), key=lambda kv: kv[1], reverse=True)[:2]
    return lang if first >= 2 and first - second >= 2 else fallback
