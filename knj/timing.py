import hashlib
import json
from bisect import bisect_right
from dataclasses import dataclass, field
from pathlib import Path

from knj.doc import Doc


@dataclass
class Timing:
    """Parallel to Doc.words: starts[i]/ends[i] are seconds into the audio for word i.

    unmatched holds the word ranges that were not found in the audio; their times are a guess.
    """

    name: str
    starts: list[float]
    ends: list[float]
    unmatched: list[tuple[int, int]] = field(default_factory=list)

    def word_at(self, t: float) -> int:
        return max(bisect_right(self.starts, t) - 1, 0)


def text_hash(doc: Doc) -> str:
    return hashlib.sha256(doc.text.encode()).hexdigest()


def save(path: Path, doc: Doc, timing: Timing) -> None:
    words = [
        [cs, ce, round(t0 * 1000), round(t1 * 1000)] for (cs, ce), t0, t1 in zip(doc.words, timing.starts, timing.ends)
    ]
    data = {"aligner": timing.name, "text_sha256": text_hash(doc), "words": words, "unmatched": timing.unmatched}
    path.write_text(json.dumps(data, separators=(",", ":")))


def load(path: Path, doc: Doc) -> Timing:
    data = json.loads(path.read_text())
    if data["text_sha256"] != text_hash(doc):
        raise ValueError(f"{path} was made for a different text, re-run knj.align")
    return Timing(
        data["aligner"],
        [w[2] / 1000 for w in data["words"]],
        [w[3] / 1000 for w in data["words"]],
        [tuple(r) for r in data.get("unmatched", [])],
    )
