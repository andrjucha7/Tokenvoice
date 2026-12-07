"""The voice catalog: the only voices and models TokenVoice ships, with their licences.

Pure data. Pocket TTS 4.x has one model per language, and each catalog voice is a
per-language embedding of the same speaker, so every voice exists for every model.
Fitness #9 checks the sources against this allowlist.
"""

from __future__ import annotations

from dataclasses import dataclass

REPO = "kyutai/pocket-tts-without-voice-cloning"  # ungated, CC BY 4.0 (spike S5)
LICENSE = "CC BY 4.0"


@dataclass(frozen=True)
class Voice:
    id: str
    name: str
    gender: str
    source: str
    license: str = LICENSE


@dataclass(frozen=True)
class File:
    """One file of a model, pinned: its path under `languages/<language>/` in the repo, the
    commit it is fetched at, and its size and sha256 (spike S7; `tokenizer.json`'s sha256 is
    ours, since Hugging Face only states its git sha1)."""

    path: str
    commit: str
    size: int
    sha256: str


@dataclass(frozen=True)
class Model:
    language: str  # Pocket TTS language name
    files: tuple[File, ...] = ()
    repo: str = REPO
    license: str = LICENSE
    code_license: str = "MIT"
    required: bool = False  # must stay installed: downloaded first, never removed

    @property
    def name(self) -> str:
        """What the app shows: "German"."""
        return self.language.title()

    @property
    def size(self) -> int:
        """Bytes on disk once downloaded."""
        return sum(f.size for f in self.files)

    def url(self, f: File) -> str:
        """Always the `resolve` URL: it redirects to a signed CDN URL that expires."""
        return f"https://huggingface.co/{self.repo}/resolve/{f.commit}/languages/{self.language}/{f.path}"


VCTK = "VCTK corpus (CSTR, University of Edinburgh)"

VOICES: tuple[Voice, ...] = (
    Voice("jane", "Sarah", "female", f"{VCTK}, speaker p339"),
    Voice("anna", "Nancy", "female", f"{VCTK}, speaker p228"),
    Voice("alba", "James", "male", "Alba MacKenna"),
    Voice("charles", "Steven", "male", f"{VCTK}, speaker p254"),
    Voice("michael", "David", "male", f"{VCTK}, speaker p360"),
)

# The commits Pocket TTS 4.0.1's configs pin; voices are pinned to a7056f5 in every language.
_ENGLISH = (
    File("model.safetensors", "a7056f505a4a8ca72d8b5fb1440071d6f1a35739", 219029196, "4c56cbd171c63e8a26ea61f5d48b8a0cd8f3c51f4652c0ab9a19bfcced8c931d"),
    File("tokenizer.json", "00eac05ed3d16bdc3f6b5d598874019c34a89214", 245020, "f498428e1eafee50492f7be13dc9bfafcfc12e508cd0eb1b01c92ecd5d8c6687"),
    File("embeddings/jane.safetensors", "a7056f505a4a8ca72d8b5fb1440071d6f1a35739", 7325496, "f802b7b0ce91578dc5448e1cdf4827695e64a34cc6b2f95989dc335082522887"),
    File("embeddings/anna.safetensors", "a7056f505a4a8ca72d8b5fb1440071d6f1a35739", 7620408, "626a19a37e3cbf5cac1e6893748c3f0dd2081b26b1ce787ae0deb42cb1ddb7f6"),
    File("embeddings/alba.safetensors", "a7056f505a4a8ca72d8b5fb1440071d6f1a35739", 6244152, "5850f417028fb2bf6de31e5e395e56ee7a21ac0e52ef31aebd4a6a2847d72e9c"),
    File("embeddings/charles.safetensors", "a7056f505a4a8ca72d8b5fb1440071d6f1a35739", 6195000, "007c66f069aa3a564139974e5d4e1e1902ae95d91e76963bee64f4309a75cf8f"),
    File("embeddings/michael.safetensors", "a7056f505a4a8ca72d8b5fb1440071d6f1a35739", 7128888, "9f6538650ed3b664ab847d05244f51f04db22ce7ea00e2b285f51d91d6308ce0"),
)
_GERMAN = (
    File("model.safetensors", "1e08e6a23401048648a9fdcfde2f89348215c2a7", 219029196, "9fe42605604832349e3f495177bde56b77ae8fee73b2ed4b63236092ccde7621"),
    File("tokenizer.json", "4e1e0a3e611c51c0b4ed8174fc10f32a54644303", 245966, "2d77849811e3d1b6ae80e5b11b203f57e1847901104d8a0573b34f46f8dddb53"),
    File("embeddings/jane.safetensors", "a7056f505a4a8ca72d8b5fb1440071d6f1a35739", 7325496, "bd1bc91fd38a724b14f5c9cb4d67327f968568beb28d72fe7bb81f0fba75b685"),
    File("embeddings/anna.safetensors", "a7056f505a4a8ca72d8b5fb1440071d6f1a35739", 7620408, "54e036b70a09478ed11a5108c1e651c6d59ddd63db8191ad9b8264c0cc0d677e"),
    File("embeddings/alba.safetensors", "a7056f505a4a8ca72d8b5fb1440071d6f1a35739", 6244152, "e34da39d613abe74a8a255426c816738372f085a83604c0c441845d7ae6c8192"),
    File("embeddings/charles.safetensors", "a7056f505a4a8ca72d8b5fb1440071d6f1a35739", 6195000, "81199ad1a12f63dc2d47df1da3c55ca010cfe9e222ddffbeea056c372450af0b"),
    File("embeddings/michael.safetensors", "a7056f505a4a8ca72d8b5fb1440071d6f1a35739", 7128888, "cf14510456e4a0047160f052ccaa35a24b012eddf260b593b64dfa9fa1fe6d73"),
)
_SPANISH = (
    File("model.safetensors", "1e08e6a23401048648a9fdcfde2f89348215c2a7", 219029196, "c4988ff376692f2ab1e85b17350755b08f16e49c0b5f0de8b271efa9abd71de7"),
    File("tokenizer.json", "4e1e0a3e611c51c0b4ed8174fc10f32a54644303", 246610, "9ade09bbdc64ab2b59952b90773fa0890b780ece4fd5aef0d36a00c6ad5f0531"),
    File("embeddings/jane.safetensors", "a7056f505a4a8ca72d8b5fb1440071d6f1a35739", 7325496, "a1f1c36c155e84da0bce58d635128059413e618324d47f9679aa012d8bdeb9a0"),
    File("embeddings/anna.safetensors", "a7056f505a4a8ca72d8b5fb1440071d6f1a35739", 7620408, "1a8b159d01e983321c8be53b9acfcf66fe069ac9b03e5432043972ebc8bd36f3"),
    File("embeddings/alba.safetensors", "a7056f505a4a8ca72d8b5fb1440071d6f1a35739", 6244152, "3054baa9d54a47667ff333a95f4d3ed9dc7d31ada1fe99cee334d2bb6f1a5029"),
    File("embeddings/charles.safetensors", "a7056f505a4a8ca72d8b5fb1440071d6f1a35739", 6195000, "e3571dae96c2a1fdac148a1c474ae48f4b1fcd696dabbaa753d64514c294ef3c"),
    File("embeddings/michael.safetensors", "a7056f505a4a8ca72d8b5fb1440071d6f1a35739", 7128888, "3512b08d2594526394297c018ecf5cd78995adbae15160b71ce6f1cc2f75642a"),
)
_FRENCH = (
    File("model.safetensors", "1e08e6a23401048648a9fdcfde2f89348215c2a7", 219029196, "56366cfed6c25bfcd3bf4c61e66e06efaf52e78a5d06e1dcade1c588495bc699"),
    File("tokenizer.json", "8843db76457a91db32077edf8dfcd1c0e3e755fd", 246403, "6211acffe9cb95172f71f0051f18e26ea305b2b32ea00b331ee976551c70887f"),
    File("embeddings/jane.safetensors", "a7056f505a4a8ca72d8b5fb1440071d6f1a35739", 7325496, "1482685d8a1a22a7294df650f61293bab353445710e26a60ae057cbf4ad85221"),
    File("embeddings/anna.safetensors", "a7056f505a4a8ca72d8b5fb1440071d6f1a35739", 7620408, "7a7fae31e4b0e16102cb2514f96189cdb57c8403f5f7aba2b37aa942e2d03488"),
    File("embeddings/alba.safetensors", "a7056f505a4a8ca72d8b5fb1440071d6f1a35739", 6244152, "4c80b1438668290542068bbc9515abd2c267f4cc86764c6633fcde395d1b2681"),
    File("embeddings/charles.safetensors", "a7056f505a4a8ca72d8b5fb1440071d6f1a35739", 6195000, "956942f32745023f512ca99a45514648c8bbf4a4edc5bb5fdcb7c1a5dd5fbf97"),
    File("embeddings/michael.safetensors", "a7056f505a4a8ca72d8b5fb1440071d6f1a35739", 7128888, "7dc7c44c71e514fcec8203a310676c410b3a68280dd52f6d60c424d51a8b638a"),
)

MODELS: dict[str, Model] = {
    "en": Model("english", _ENGLISH, required=True),
    "de": Model("german", _GERMAN),
    "es": Model("spanish", _SPANISH),
    "fr": Model("french", _FRENCH),
}

# At least one language must be required: the voices' state is the required languages' state,
# and `/voices` previews the first required one when no language is named.
def first_required(models: dict[str, Model]) -> str:
    code = next((code for code, m in models.items() if m.required), None)
    if code is None:
        raise RuntimeError("voices.MODELS marks no language required; at least one must be")
    return code


PREVIEW = first_required(MODELS)

DEFAULT = {"en": "jane", "de": "jane", "es": "jane", "fr": "jane"}  # `[voices]` in config.toml overrides these (S9)

_BY_ID = {v.id: v for v in VOICES}
IDS = frozenset(_BY_ID)


def get(voice_id: str) -> Voice:
    """The catalog voice; KeyError for anything not in the catalog."""
    return _BY_ID[voice_id]


def default_for(lang: str) -> Voice:
    return _BY_ID[DEFAULT.get(lang, DEFAULT["en"])]


def acknowledgements() -> str:
    vctk = [v.name for v in VOICES if v.source.startswith(VCTK)]
    others = [v for v in VOICES if not v.source.startswith(VCTK)]
    lines = [
        "Speech synthesis: Pocket TTS by Kyutai (Manu Orsini, Simon Rouard, Gabriel De Marmiesse, "
        f"Václav Volhejn, Neil Zeghidour, Alexandre Défossez). Model weights {LICENSE}, "
        f"code MIT. https://huggingface.co/{REPO}",
        f"Voices {', '.join(vctk)}: speakers of the {VCTK}, {LICENSE}.",
    ]
    lines += [f"Voice {v.name}: recorded by {v.source}, {v.license}." for v in others]
    return "\n".join(lines)
