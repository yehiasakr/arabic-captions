"""Translation with CTranslate2 and sentencepiece, without argostranslate.

The Argos language packages are CTranslate2 models with a sentencepiece model
beside them, and that is all this module needs: it reads the same package
index, downloads the same files, and runs the same models. argostranslate
brings stanza, and stanza brings torch and the CUDA libraries - gigabytes for
a sentence splitter we do ourselves.

The layout of a downloaded package is the one Argos publishes:

    <data>/sutur/models/<from>_<to>/
        metadata.json
        model/                 CTranslate2 model
        sentencepiece.model

where <data> is ``$XDG_DATA_HOME`` or ``~/.local/share``.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import urllib.request
import zipfile
from typing import Callable, Dict, List, Optional, Sequence, Tuple

__all__ = [
    "INDEX_URL",
    "MODEL_DIR",
    "install_size_note",
    "installed_pairs",
    "data_dir",
    "package_dir",
    "ensure_pair",
    "translate_text",
]

INDEX_URL = "https://raw.githubusercontent.com/argosopentech/argospm-index/main/index.json"
USER_AGENT = "sutur (+https://github.com/yehiasakr/sutur)"

# Argos splits long text into sentences with stanza; this is the punctuation
# that ends a sentence in the languages the packages cover.
_SENTENCE_ENDS = ".!?؟۔。！？\n"


class EngineError(RuntimeError):
    """The engine or a language package is missing or unusable."""


def data_dir() -> str:
    root = os.environ.get("XDG_DATA_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "share"
    )
    return os.path.join(root, "sutur", "models")


def package_dir(source: str, target: str) -> str:
    return os.path.join(data_dir(), "%s_%s" % (source, target))


def _read_metadata(path: str) -> Dict:
    with open(os.path.join(path, "metadata.json"), encoding="utf-8") as handle:
        return json.load(handle)


def installed_pairs() -> set:
    """The ``(from, to)`` pairs already unpacked on this machine."""
    root = data_dir()
    pairs = set()
    if not os.path.isdir(root):
        return pairs
    for name in os.listdir(root):
        if "_" not in name:
            continue
        path = os.path.join(root, name)
        if not os.path.isfile(os.path.join(path, "metadata.json")):
            continue
        try:
            metadata = _read_metadata(path)
        except Exception:
            continue
        source = metadata.get("from_code") or name.split("_")[0]
        target = metadata.get("to_code") or name.split("_")[-1]
        pairs.add((source, target))
    return pairs


def _fetch_index() -> List[Dict]:
    try:
        request = urllib.request.Request(INDEX_URL, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise EngineError(
            "could not fetch the language package list from %s: %s" % (INDEX_URL, exc)
        ) from None


def _install(entry: Dict, destination: str) -> None:
    links = entry.get("links") or []
    if not links:
        raise EngineError("the package entry for %s has no download link" % entry.get("code"))
    url = links[0]
    os.makedirs(os.path.dirname(destination), exist_ok=True)
    with tempfile.TemporaryDirectory() as staging:
        archive = os.path.join(staging, "package.argosmodel")
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=120) as response, open(
                archive, "wb"
            ) as handle:
                shutil.copyfileobj(response, handle)
        except Exception as exc:
            raise EngineError("could not download %s: %s" % (url, exc)) from None
        try:
            with zipfile.ZipFile(archive) as zipped:
                zipped.extractall(staging)
        except Exception as exc:
            raise EngineError("the package %s is not a readable archive: %s" % (url, exc)) from None
        unpacked = [
            os.path.join(staging, name)
            for name in os.listdir(staging)
            if os.path.isdir(os.path.join(staging, name)) and name != "__MACOSX"
        ]
        source = unpacked[0] if unpacked else staging
        if not os.path.isfile(os.path.join(source, "metadata.json")):
            raise EngineError("the package %s has no metadata.json in it" % url)
        if os.path.isdir(destination):
            shutil.rmtree(destination)
        shutil.move(source, destination)


def ensure_pair(
    source: str,
    target: str,
    allow_download: bool = True,
    on_progress: Optional[Callable[[str], None]] = None,
) -> None:
    """Make sure a path from ``source`` to ``target`` is on the machine.

    A direct package is used when there is one; otherwise the path goes through
    English, exactly as the Argos packages are laid out.
    """
    if source == target:
        return
    have = installed_pairs()
    if (source, target) in have or ((source, "en") in have and ("en", target) in have):
        return
    if not allow_download:
        raise EngineError(
            "no %s to %s package is installed; run it once with the download "
            "allowed, or unpack the package into %s yourself"
            % (source, target, data_dir())
        )
    if on_progress:
        on_progress("looking up the language packages (this list downloads once)")
    index = _fetch_index()
    entries = {
        (item.get("from_code"), item.get("to_code")): item
        for item in index
        if item.get("from_code") and item.get("to_code")
    }
    if (source, target) in entries:
        legs = [(source, target)]
    else:
        legs = [leg for leg in ((source, "en"), ("en", target)) if leg not in have]
        for leg in legs:
            if leg not in entries:
                raise EngineError(
                    "there is no %s to %s package, directly or through English"
                    % (source, target)
                )
    for from_code, to_code in legs:
        entry = entries[(from_code, to_code)]
        size = entry.get("package_size")
        if on_progress:
            on_progress(
                "downloading the %s to %s package once, about %s"
                % (from_code, to_code, "%.0f MB" % (size / 1e6) if size else "a hundred megabytes")
            )
        _install(entry, package_dir(from_code, to_code))


def split_sentences(text: str) -> List[str]:
    """Break text at sentence ends, so the engine never sees a whole document.

    This is what argostranslate uses stanza for. A model translates one
    sentence at a time; handing it a paragraph makes it drop things.
    """
    pieces: List[str] = []
    current: List[str] = []
    for character in text:
        current.append(character)
        if character in _SENTENCE_ENDS:
            piece = "".join(current).strip()
            if piece:
                pieces.append(piece)
            current = []
    tail = "".join(current).strip()
    if tail:
        pieces.append(tail)
    return pieces or ([text.strip()] if text.strip() else [])


class _Model:
    """One direction: a CTranslate2 model and its sentencepiece model."""

    def __init__(self, path: str):
        import ctranslate2
        import sentencepiece

        self.path = path
        self.sp = sentencepiece.SentencePieceProcessor(
            model_file=os.path.join(path, "sentencepiece.model")
        )
        self.translator = ctranslate2.Translator(
            os.path.join(path, "model"), device="cpu", compute_type="int8"
        )

    def translate(self, text: str) -> str:
        tokens = self.sp.encode(text, out_type=str)
        if not tokens:
            return ""
        results = self.translator.translate_batch([tokens], beam_size=4)
        text = self.sp.decode(results[0].hypotheses[0])
        # some packages leave the sentencepiece boundary marker in the decoded
        # text; it is a space, not a character anyone wants to read
        text = text.replace("\u2581", " ")
        return " ".join(text.split())


_cache: Dict[Tuple[str, str], _Model] = {}


def _model(source: str, target: str) -> _Model:
    key = (source, target)
    if key not in _cache:
        path = package_dir(source, target)
        if not os.path.isdir(path):
            raise EngineError("the %s to %s package is not unpacked at %s" % (source, target, path))
        try:
            _cache[key] = _Model(path)
        except ImportError as exc:
            raise EngineError(
                "translation needs ctranslate2 and sentencepiece: pip install "
                '"sutur[translate]" (%s)' % exc
            ) from None
    return _cache[key]


def _direct(text: str, source: str, target: str) -> str:
    return _model(source, target).translate(text)


def translate_text(text: str, source: str, target: str) -> str:
    """Translate one piece of text, sentence by sentence, through English if needed."""
    if source == target or not text.strip():
        return text
    have = installed_pairs()
    pieces = split_sentences(text)
    out: List[str] = []
    for piece in pieces:
        if (source, target) in have:
            translated = _direct(piece, source, target)
        else:
            through_english = _direct(piece, source, "en")
            translated = _direct(through_english, "en", target)
        out.append(translated)
    return " ".join(part for part in out if part)


def install_size_note() -> str:
    """What the extra costs on disk, for the README and the error messages."""
    return "ctranslate2, sentencepiece and numpy, about 200 MB in a fresh environment"
