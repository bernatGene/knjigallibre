"""A book is a directory with a book.toml; its chapters are NAME.txt + NAME.<audio> pairs, in name order.

NAME.timing.json next to them holds the word timings (written by knj.align), bookmark.json the reading position.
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


@dataclass
class Book:
    path: Path
    title: str
    author: str
    lang: str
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
    return Book(path, meta.get("title", path.name), meta.get("author", ""), meta.get("lang", ""), chapters)


def library(root: Path) -> list[Book]:
    return [load(manifest.parent) for manifest in sorted(root.glob("*/book.toml"))]
