import json
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from pathlib import Path

from knj import timing
from knj.doc import Doc


@dataclass
class Translation:
    """Stretches of Doc.words and how they read in another language: words starts[i]..ends[i] are texts[i].

    The stretches are in order and do not overlap, and words may be left without one.
    """

    name: str
    lang: str
    starts: list[int]
    ends: list[int]
    texts: list[str]

    def over(self, a: int, b: int) -> range:
        """The stretches that share a word with words a..b."""
        return range(bisect_right(self.ends, a), bisect_left(self.starts, b))

    def exact(self, a: int, b: int) -> str | None:
        """How words a..b read, when they are made of whole stretches."""
        found = self.over(a, b)
        if not found or self.starts[found[0]] != a or self.ends[found[-1]] != b:
            return None
        if any(self.ends[i] != self.starts[i + 1] for i in found[:-1]):
            return None
        return " ".join(self.texts[i] for i in found)


def save(path: Path, doc: Doc, translation: Translation) -> None:
    data = {
        "name": translation.name,
        "lang": translation.lang,
        "text_sha256": timing.text_hash(doc),
        "ranges": list(zip(translation.starts, translation.ends, translation.texts)),
    }
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def load(path: Path, doc: Doc) -> Translation | None:
    """None when there is no file, or it was made for a different text: the reader then goes without."""
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if data["text_sha256"] != timing.text_hash(doc):
        return None
    ranges = data["ranges"]
    return Translation(
        data["name"], data["lang"], [r[0] for r in ranges], [r[1] for r in ranges], [r[2] for r in ranges]
    )
