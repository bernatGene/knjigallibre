"""A book is a directory with a book.toml; its chapters are NAME.txt + NAME.<audio> pairs, in name order.

book.toml, all optional: title, author, lang (of the text), target (the language to translate into, "en" if not
given), edition (a published translation in the book directory, as a text file named after it).

knj.build writes next to each chapter: NAME.timing.json (word timings), NAME.edition.json (the edition's
paragraphs), NAME.mt.json (machine translation of each sentence). bookmark.json is the reading position.
"""

import tomllib
from dataclasses import dataclass
from pathlib import Path

# what libsndfile reads
AUDIO = (".wav", ".mp3", ".flac", ".ogg", ".opus")


@dataclass
class Chapter:
    text: Path
    audio: Path

    @property
    def timing(self) -> Path:
        return self.text.with_suffix(".timing.json")

    @property
    def edition(self) -> Path:
        return self.text.with_suffix(".edition.json")

    @property
    def mt(self) -> Path:
        return self.text.with_suffix(".mt.json")


@dataclass
class Book:
    path: Path
    title: str
    author: str
    lang: str
    target: str
    edition: Path | None
    chapters: list[Chapter]

    @property
    def bookmark(self) -> Path:
        return self.path / "bookmark.json"


def load(path: Path) -> Book:
    meta = tomllib.loads((path / "book.toml").read_text(encoding="utf-8"))
    chapters = []
    for text in sorted(path.glob("*.txt")):
        audio = next((text.with_suffix(ext) for ext in AUDIO if text.with_suffix(ext).exists()), None)
        if audio:
            chapters.append(Chapter(text, audio))
    return Book(
        path,
        meta.get("title", path.name),
        meta.get("author", ""),
        meta.get("lang", ""),
        meta.get("target", "en"),
        path / meta["edition"] if "edition" in meta else None,
        chapters,
    )


def library(root: Path) -> list[Book]:
    return [load(manifest.parent) for manifest in sorted(root.glob("*/book.toml"))]
