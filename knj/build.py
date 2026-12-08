"""Prepares a book for the reader from what is in its directory. Run it again after adding something.

- word timings, for the chapters that have none (needs --group align)
- the published translation named in book.toml, matched to the text by paragraph (needs --group match)
- a machine translation of every sentence (needs macOS, with both languages downloaded)

What is already there is not made again, and a step that cannot run does not stop the others: the reader works
with whatever came out.

usage: python -m knj.build BOOK_DIR
"""

import sys
from itertools import groupby, pairwise
from pathlib import Path

from knj import book, lookup, translation
from knj.doc import Doc
from knj.translation import Translation


def timings(b: book.Book, docs: list[Doc]) -> None:
    if all(chapter.timing.exists() for chapter in b.chapters):
        return
    from knj import align

    align.run(b.path)


def edition(b: book.Book, docs: list[Doc]) -> None:
    if not b.edition:
        return
    name = b.edition.stem
    made = [translation.load(chapter.edition, doc) for chapter, doc in zip(b.chapters, docs)]
    if all(t and t.name == name for t in made):
        return
    raw = b.edition.read_text(encoding="utf-8")
    from sentence_transformers import SentenceTransformer

    from knj import match

    # matched as one text: the edition need not be cut into chapters where ours is, and what only one of the two
    # has (a foreword, a passage the censor took out) is left unpaired
    spans = [(k, a, z) for k, doc in enumerate(docs) for a, z in pairwise([*doc.paragraphs, len(doc.words)])]
    source = [docs[k].text[docs[k].cut(a) : docs[k].cut(z)].strip() for k, a, z in spans]
    target = match.paragraphs(raw)
    model = SentenceTransformer(match.MODEL)
    beads, _ = match.match(match.embed(model, source), match.embed(model, target))
    found = [Translation(name, b.target, [], [], []) for _ in docs]
    paired = 0
    for s0, s1, t0, t1, score in beads:
        if score is None:
            continue
        paired += s1 - s0
        # a pairing that runs over a chapter end goes to both chapters
        for k, part in groupby(spans[s0:s1], key=lambda span: span[0]):
            part = list(part)
            found[k].starts.append(part[0][1])
            found[k].ends.append(part[-1][2])
            found[k].texts.append("\n".join(p.removeprefix("# ") for p in target[t0:t1]))
    for chapter, doc, t in zip(b.chapters, docs, found):
        translation.save(chapter.edition, doc, t)
    print(f"edition: {paired} of {len(source)} paragraphs found in {name} ({len(target)} paragraphs)")


def machine(b: book.Book, docs: list[Doc]) -> None:
    helper = lookup.Helper()
    for chapter, doc in zip(b.chapters, docs):
        made = translation.load(chapter.mt, doc)
        if made and made.lang == b.target:
            continue
        # sentence by sentence, so that each one keeps its own translation
        bounds = list(pairwise([*doc.sentences, len(doc.words)]))
        texts = []
        for i in range(0, len(bounds), 100):
            batch = [doc.text[doc.cut(a) : doc.cut(z)].strip() for a, z in bounds[i : i + 100]]
            texts += helper.translate(batch, b.lang, b.target)
            print(f"\rmachine: {chapter.text.name} {len(texts)}/{len(bounds)} sentences", end="", flush=True)
        print()
        starts, ends = [a for a, _ in bounds], [z for _, z in bounds]
        translation.save(chapter.mt, doc, Translation("machine translation", b.target, starts, ends, texts))


def main() -> None:
    b = book.load(Path(sys.argv[1]))
    docs = [Doc.load(chapter.text) for chapter in b.chapters]
    for step in (timings, edition, machine):
        try:
            step(b, docs)
        except (ImportError, OSError, lookup.Error) as error:
            print(f"{step.__name__} skipped: {error}")


if __name__ == "__main__":
    main()
