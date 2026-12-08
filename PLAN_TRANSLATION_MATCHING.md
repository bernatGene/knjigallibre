# English Edition Matching Plan

## Current State

### Completed

- `knj/match.py`: paragraph matcher for a whole book, tried on Roadside Picnic (see Section 3 and 5).
  - Run: `uv run --group match python -m knj.match SOURCE.txt TARGET.txt OUT.json`
  - Result: `texts/picnic_ru_en.match.json` (paragraph index ranges and scores).
- `knj/build.py`: matches the edition named in `book.toml` to the book's chapters and writes the sidecars (Section 4).
  - Run: `uv run --group match python -m knj.build BOOK_DIR`
  - Done for `books/ru_picnic_arestovich` with Bormashenko 2012.
- The reader shows it: sidebar, and next to the machine translation of a selected sentence.
- Usable from the word sync work:
  - `knj/doc.py`: text as words, with sentence and paragraph starts as word indices.
  - Sidecar convention: `NAME.timing.json` next to the chapter, tied to the text by a hash.
  - Decision: everything is anchored on (chapter, word index).
- Source texts on disk (not in git):
  - `texts/st_exupery_le_petit_prince.txt`: 16k words, 27 chapter headings.
  - `texts/picnic_utf8.txt`: 49k words, intro + 4 numbered chapters, about 1,500 paragraphs.
- English text for Roadside Picnic: `texts/picnic_en_bormashenko.txt`, extracted from `texts/picnic_en_bormashenko.pdf`.
  - Already clean: one paragraph per line, sections marked with `# ` (foreword, interview, 1-4, afterword).
  - Novel part: about 1,340 paragraphs, 59.6k words.

### In Progress / Next Steps

Le Petit Prince uses machine translation for now (decided 2026-12-08), so the French steps are parked.

1. Read Roadside Picnic with the sidebar on and note wrong pairings.
2. Parked: English text of Le Petit Prince into `texts/`, clean the French into paragraphs, run the matcher unchanged.
3. Parked: side-by-side review file, low scores first.

---

## Objective

Find out if a published English edition can be matched to the French or Russian source by paragraph, accurately enough to show the English paragraph for whatever is being read.

## Implementation Details

### Section 1: Inputs

**Current:** Source texts, plus the English Roadside Picnic.
**Next:**
- One English edition per book as plain text in `texts/`.
- Roadside Picnic: use the Bormashenko translation (2012). It is based on the restored text, and so is ours.
  - Checked: 27 of 28 passages the Soviet editors wanted removed are in `picnic_utf8.txt`, and the "cyborg" explanation added for the censored 1980 book is not.
  - Ours is not word-identical to the restored text (one passage missing, a few reworded). The matcher has to tolerate that anyway.
  - The 2012 edition has a foreword (Le Guin) and an afterword (Boris Strugatsky). The matcher must skip them.
- Note any extra material in the English files (foreword, translator's note, afterword). The matcher must skip it.
**Files:** `texts/*_en.txt`

### Section 2: Chapters and paragraphs

**Current:** `doc.reflow` only handles the two clean sample files.
**Next:**
- French text is a PDF extraction: page numbers (`–4–`), words hyphenated across lines, paragraphs cut by page breaks. Needs cleaning before paragraphs mean anything.
- Russian text is hard-wrapped with indented paragraph starts. Simple to split.
- English Roadside Picnic needs no cleaning. Le Petit Prince in English: unknown until we have it.
- Split each text into chapters by its headings, then into paragraphs.
- The old parser (branch `rewrite.2`, `knj_parser/`) already handled the French cleanup. Reuse its rules, not its block grouping: `texts/*.blocks.json` merges paragraphs into 420-620 char blocks, which is the wrong unit here.
**Files:** `knj/doc.py` or a new `knj/ingest.py`

### Section 3: Matching

**Current:** `knj/match.py`, working on Roadside Picnic.
- Whole book at once, no chapter anchors. Headings are not needed, and extra material (foreword, afterword) falls into gaps.
- Every paragraph is embedded with LaBSE, locally. Long paragraphs are cut into pieces of about 400 characters and summed.
- Runs of 2-4 short paragraphs are also embedded as one joined text. Averaging their vectors scored true merges too low.
- Best in-order pairing by dynamic programming. Steps: 1-1, 1-n and n-1 (n up to 4), and gaps on either side.
- A gap has a cost to start and a small cost to continue, because extra material comes in runs.
- The score of a pairing is turned into odds of "translation" against "unrelated". The scale comes from the two books themselves: random pairs, and each paragraph's closest one on the other side.
- Three settings, all prior guesses, none tuned on the book: `skip` 0.01, `stay` 0.5, `merged` 0.1.
**Next:**
- Known weak spot, confirmed: a short line translated loosely ("- Ну закури" / "How about a smoke?") scores like a random pair. It is then placed by order, and sometimes attached to its neighbour instead.
- Shifted paragraph borders (2-2) are not a step. They come out as a merge plus a 1-1, which is close enough so far.
- Sentence-level matching (Bertalign) only if another book needs it.
**Files:** `knj/match.py`, new dependency group `match` in `pyproject.toml`

### Section 4: Output

**Current:**
- `knj.match` alone writes `OUT.json` with the pairings as paragraph index ranges and scores.
- `knj.build` writes a sidecar per chapter, `NAME.edition.json`, same idea as the timing file:
  - ranges of source word indices mapped to the English text,
  - the name of the edition and its language,
  - the hash of the source text. A sidecar made for another text is ignored by the reader.
- The edition is a text file in the book directory, named after the edition, and set as `edition` in `book.toml`.
- All chapters are matched as one text, then the result is cut per chapter.
- A paragraph without a match gets no range. The reader shows the machine translation there, in italics.
**Next:**
- For the test: one review file per book, source paragraph next to the matched English, with the score. Low scores first.
**Files:** `knj/build.py`, `knj/translation.py`, `books/*/NAME.edition.json`

### Section 5: Evaluation

**Current:** Roadside Picnic, 1508 Russian x 1474 English paragraphs.
- 1505 Russian paragraphs matched (1096 one to one, 188 with two or more Russian paragraphs on one English, 22 the other way).
- Skipped on the English side: foreword (15), afterword (111), a 10-paragraph passage our Russian lacks, and 7 more paragraphs. Of those 7, 4 are text our Russian lacks and 3 are mistakes (two short lines and a chapter number).
- By eye: 60 random pairings, all right. 16 random merges, 15 right. The 12 lowest scores are all the right paragraph: loose translations, or the English has extra sentences.
- A wrong pairing never moved the ones after it.
- Length check: 5 pairings differ by more than 2x from the usual ratio. All are places where the English edition has more text.
- Digit check is useless here, the book spells its numbers.
- Time: 35-60 s to embed, under 1 s to match.
**Next:**
- By eye: 50 random paragraphs per book, marked right or wrong, plus all flagged ones.
- Automatic checks that do not depend on the embedding model:
  - names and numbers present on both sides (Pilman, Redrick, "numéro 1"),
  - length ratio of each pair,
  - share of paragraphs skipped or merged.
- Check that a wrong match stays local: the paragraphs after it are right again.
- Time per book.

## Open Questions

- Which English edition of Le Petit Prince, and who provides the files? (They are kept out of git either way.)
- When two source paragraphs match one English paragraph, show the whole English paragraph for both?
- Is paragraph the right unit to show, or the page?
- LaBSE or a newer multilingual embedding model? Only worth comparing if LaBSE falls short.
- Machine translation as the fallback when no edition exists: done, same sidecar format (`NAME.mt.json`, one range per sentence).

## Success Criteria

- [ ] At least 95% of the checked paragraphs show the right English text.
- [ ] No wrong match shifts the paragraphs after it.
- [ ] Every wrong match in the sample was flagged as low score.
- [ ] Extra material in the English edition is skipped, not matched to something.
- [ ] A whole book is matched in under a minute, locally.
- [x] The result is stored against source word indices, per chapter.
