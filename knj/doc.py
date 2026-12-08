import re
from pathlib import Path

WORD = re.compile(r"\w+(?:[’'\-]\w+)*")
SENTENCE_GAP = re.compile(r"[.!?…\n]")
# the end of a sentence with what closes it, as in «...!» or the French « ... ! »
SENTENCE_END = re.compile(r"[.!?…][^\w\s]*(?:\s+[»”])*")


def reflow(raw: str) -> str:
    lines = [line.strip() for line in raw.strip().splitlines()]
    hard_wrapped = max(map(len, lines)) <= 100
    if not hard_wrapped:
        return "\n".join(re.sub(r"\s+", " ", line) for line in lines if line)
    paragraphs = re.split(r"\n\s*\n", "\n".join(lines))
    return "\n".join(re.sub(r"\s+", " ", p) for p in paragraphs)


class Doc:
    """Text is the source of truth; a word is a char span into it, addressed by index."""

    def __init__(self, text: str):
        self.text = text
        self.words = [m.span() for m in WORD.finditer(text)]
        self.starts = [s for s, _ in self.words]
        self.sentences = []
        self.paragraphs = []
        prev_end = 0
        for i, (start, end) in enumerate(self.words):
            gap = text[prev_end:start]
            if i == 0 or SENTENCE_GAP.search(gap):
                self.sentences.append(i)
            if i == 0 or "\n" in gap:
                self.paragraphs.append(i)
            prev_end = end

    @classmethod
    def load(cls, path: Path) -> Doc:
        return cls(reflow(path.read_text(encoding="utf-8")))

    def word(self, i: int) -> str:
        start, end = self.words[i]
        return self.text[start:end]

    def cut(self, i: int) -> int:
        """Where the text from word i on begins: text[cut(a):cut(b)] is words a..b with their punctuation."""
        if i >= len(self.words):
            return len(self.text)
        if i == 0:
            return 0
        before, start = self.words[i - 1][1], self.starts[i]
        line = self.text.rfind("\n", before, start)
        if line >= 0:
            return line + 1
        end = SENTENCE_END.search(self.text, before, start)
        return end.end() if end else start

    def layout(self, width: int) -> list[tuple[int, int]]:
        """Wrap into display lines as char spans; (n, n) is a blank line between paragraphs."""
        lines = []
        offset = 0
        for paragraph in self.text.split("\n"):
            if lines:
                lines.append((offset, offset))
            line_start = line_end = None
            for m in re.finditer(r"\S+", paragraph):
                start, end = m.start() + offset, m.end() + offset
                if line_start is not None and end - line_start > width:
                    lines.append((line_start, line_end))
                    line_start = None
                if line_start is None:
                    line_start = start
                line_end = end
            if line_start is not None:
                lines.append((line_start, line_end))
            offset += len(paragraph) + 1
        return lines
