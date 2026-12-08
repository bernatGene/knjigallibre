# Rewrite log

## Goal

- Full rewrite. Only the rough idea stays: narrate a book as audio.
- Languages: French, Russian.
- Architecture must not depend on one TTS model.
- Must be free and run locally. Non-commercial licenses are fine.
- Target: a full book in minutes, not hours.

## 2026-12-06 TTS model test

- Hardware: M5, 24 GB.
- Test texts: Le Petit Prince ch. 1, Roadside Picnic start of ch. 1.
- Samples and texts are in `samples/`.

Verdicts (by ear):

- FR: OmniVoice is best.
- FR: Kokoro `ff_siwis` is acceptable. Kokoro voices from other languages are not.
- RU: Supertonic 3 voice M3 is best.
- RU: Silero v5 is acceptable but sounds rushed.
  - `eugene` reads too fast.
  - `aidar` speed is fine, but it skips commas.
- Qwen dropped: voice drifts on long text, hours per book.

Measured speed (x realtime):

- Silero 120-160
- Piper 19-35
- Kokoro 10
- Supertonic 6
- Pocket TTS 3
- OmniVoice 1.2

## 2026-12-06 decisions

- Model choice is parked for now.
- Working picks: Silero `aidar` for RU, Kokoro `ff_siwis` for FR.
- Both full books generated with these picks, one file per chapter, in `samples/book_*`.
  - Roadside Picnic: 6.3 h of audio in 4.3 min.
  - Le Petit Prince: 1.7 h of audio in 9.1 min.
- Repo reset to a clean start on branch `rewrite.3`.
- Old code stays on branch `rewrite.2`.
- Old uncommitted changes are saved in tag `old-uncommitted-wip`.
- `texts/` and `samples/` are kept on disk, not in git.

## 2026-12-06 word sync test

- Scaffold in `knj/`: `book`, `doc` (text, words), `timing`, `player`, `align`, `tui`.
- Text is the source of truth. A word is a char span, addressed by index.
- Timing is two arrays parallel to the words (start, end). Time to word is a bisect.
- Timing is precomputed, stored as `NAME.timing.json` next to the chapter.
- Aligner: MMS forced alignment (torchaudio `MMS_FA` + uroman). Independent of the TTS model.
  - 197 s of RU audio aligned in 6 s, model load included.
  - Word starts vs audio onsets after pauses: FR median +30 ms (max 70), RU median +65 ms (max 150).
- Live calculation (spread words by letter count) is not usable: median error 300 ms, up to 1.3 s.
- Player: sounddevice, whole file decoded to memory with ffmpeg, position taken from the DAC clock.
- Audio broke up at every word with `latency="low"`: 0.6 ms buffers, the Python callback waits on the UI for the GIL.
  - Fixed with `latency=0.1`. Late callbacks in 12 s of playback: 26 before, 0 after.
- By ear: sync works well. Silero `xenia` (RU) and Kokoro `ff_siwis` (FR) are acceptable.

## 2026-12-06 book structure and menu

- A book is a directory with a `book.toml` (`title`, `author`, `lang`, all optional).
- Chapters are `NAME.txt` + `NAME.<audio>` pairs in name order, plus `NAME.timing.json`.
- Library is `books/` (not in git). One book per sample recording (20), named like the sample, all aligned.
  - Onset check is clean for all but OmniVoice (FR and RU), which has outliers of 0.2-1 s. Not listened to.
- `uv run knj [LIBRARY_DIR]` opens a menu of books. `q` in a book goes back to the menu.
- Chapters: `[` and `]` switch, the next one starts when one ends.
- `uv run --group align python -m knj.align BOOK_DIR` aligns chapters that have no timing file.

## 2026-12-07 direction

- Target is language learning.
- The current TUI is in line with the concept. Use it as the scaffold for the planned features.
- Pages like Kindle instead of infinite scroll.
  - Page count follows the terminal size.
  - Show a page counter.
- Next for the MVP:
  - Bookmark: keep the position, resume on it.
  - Dictionary (a real one).
  - Personal dictionary: add words to it.
  - Translation: visual mode (vim-like) selects text, a command opens a sidebar with the translation.
- Import a real audiobook narration: generate `book.toml` and timings for it.
  - Same step as for generated audio, as long as the text is the same.
  - Real narrations will not match exactly. Needs fault-tolerant matching. Doable, still work.
- Everything is anchored on (chapter, word index): bookmarks, dictionary entries, translations. Pages are derived from it.
- Translations are precomputed at book-build time, stored next to the timings.
- If a published translation exists in a dominant language (English), match it to the source and offer that one.
  - Match by page/paragraph, fault tolerant, like the audio matching.
  - Show the full paragraph, not the user selection.
- Later: simplify and clean up the TUI.
  - Bottom bar reduced to hints for the main commands.
  - Command palette.
  - List of shortcuts.

## 2026-12-07 translation matching

- Roadside Picnic: English edition is Bormashenko 2012 (restored text, like ours). Text in `texts/picnic_en_bormashenko.txt`.
- `knj/match.py`: matches paragraphs of a whole book to its translation, in order. No chapter headings needed.
  - LaBSE vectors, runs locally. Short runs of paragraphs are embedded joined, so merges score right.
  - Pairings: 1-1, 1-n, n-1 (n up to 4), and gaps on either side. A gap costs to start, little to continue.
  - Score scale is read off the two books (random pairs vs each paragraph's closest one). No tuned thresholds.
- Result on Roadside Picnic (1508 RU x 1474 EN paragraphs): about 35-60 s to embed, under 1 s to match.
  - 1505 of 1508 Russian paragraphs matched. Foreword, afterword and a 10-paragraph passage missing in our Russian are skipped.
  - 60 random pairings checked by eye: all right. Lowest scores are loose translations or edition differences, still right.
  - Known errors: 2 short dialogue lines attached to the neighbouring paragraph instead of their own.
- Our Russian text is shorter than the restored one in more places than first counted (the English has extra sentences).

## 2026-12-07 real narration import

- Narration: Roadside Picnic read by Arestovich, YouTube playlist, 4 parts, 5.6 h.
  - Downloaded with `pytubefix`. `pytube` lists no videos for the playlist.
  - Wav copies in `samples/ru_picnic_narration/`.
- Book entry: `books/ru_picnic_arestovich/`. One chapter per part, the prologue is in part 1.
  - Audio is the source opus, remuxed, 290 MB.
  - Text split by a one-off script, not in the repo.
- Aligner rewritten for long narrations that do not follow the text exactly.
  - The same MMS model is decoded on its own: the letters it hears, each with its frame.
  - Letter runs shared with the text are found by unique k-mers kept in order, again with shorter k inside the gaps.
  - A word that starts inside a shared run is a pin. Forced alignment runs only between pins.
  - More than 20 words without a pin, or less audio than the text needs: not found.
    - These words advance at the narrator's pace from the last pin, then are skipped when the audio runs out.
  - Over 10 s more audio than the text needs: a wildcard after each word takes it. The highlight waits there.
  - The timing file lists the word ranges that were not found (`unmatched`).
- Alignment scores are not used: short spoken words score low, and unrelated audio scores fine.
- This narration follows the text closely.
  - 84% of the words are pins. Longest stretch without one: 9 words, 5.5 s.
  - About 120 of 46,000 words not found, at most 4 in a row. No audio longer than 4 s outside the text.
  - Word starts after a pause vs audio onset: median +20 ms in all 4 parts.
- Cost: 6.7 min for the whole book. Per part 80-130 s, of which the matching is under 1 s.
- Fault test on part 1 (text removed, audio cut, audio replaced, intro and outro added): all other words keep their times.
- Sample books give the same timings as before: median difference 0 ms.

## 2026-12-07 streaming player, bookmark

- The 7 s open was all ffmpeg decoding the whole chapter. Text, layout and timings take under 10 ms each.
- Player now reads from the file while playing (`soundfile`, libsndfile). Nothing is held in memory.
  - 1.5 h opus chapter: open 1 ms, seek 2.5 ms, samples identical to the ffmpeg decode the timings were made on.
  - In the reader the chapter is on screen within 0.25 s. No sharding of audio or timings needed.
  - Audio thread reads the file, UI thread seeks it, one lock between them. Callback takes 1 ms per 85 ms buffer.
  - Output keeps the file's channels (was a mono downmix).
- `.m4a` is no longer a chapter format: libsndfile does not read it. Convert on import.
- ffmpeg is now only needed by `knj.align`.
- Bookmark: `bookmark.json` in the book directory, `{chapter, word}` of the voice position.
  - Saved on leaving the book and every 5 s when it changed.
  - Opening a book resumes there, paused. The menu starts on the last read book.
- Tested with a muted stream and by driving the TUI in tmux. Not listened to.

## 2026-12-08 translation in the TUI

- Sidebar is a toggle, off by default. It shows the full sidecar text (the English) and advances with the main text.
- Selecting a sentence or a word gives its translation as an overlay, or as a sub-window in the sidebar. Not decided which.
  - Word: definition in the book's language plus a translation.
- Sources: matched published edition first, machine translation precomputed at build time otherwise.
- macOS APIs through one Swift helper (agreed): Translation, Dictionary, lemmatizer.
- Apple Translation tested from a plain command-line process (macOS 26, throwaway probe, not in the repo).
  - Works for ru and fr. Target must be `en-GB`: that is what is downloaded, plain `en` means US and fails.
  - Whole Roadside Picnic (1508 paragraphs, 297k chars): 191 s. About 1,500 chars/s.
  - Sentence by sentence costs the same time. 77 of 100 paragraphs come out identical to translating them whole.
  - So: precompute per sentence, keyed by the sentence's word range. Sentences stay aligned, a paragraph is its sentences joined.
  - A live call for one sentence: about 0.2 s warm, 1-18 s the first time a language pair is used.
  - Two jobs at once stalled (seen once, ru batch plus a fr call). The helper must run one at a time.
  - `highFidelity` and `lowLatency` gave identical output for ru to en-GB.
  - Quality: literal. Meaning comes through, slang and idioms often do not ("спецовки" became "special products").
- macOS dictionary tested (throwaway probe).
  - A specific dictionary can be picked with the private functions, also one that is not active in Dictionary.app.
  - Inflected Russian forms find their entry (хранилища, покойника, стоим, бьется). No lemmatizer needed for that.
  - On this Mac: Russian and Russian-English are downloaded. French (Multidictionnaire, Oxford-Hachette) are not.
  - Apple's lemmatizer works for fr and ru but makes mistakes (стоим as стоить). Fallback only.
- Sentence selection with a published edition: the edition is only matched by paragraph. Show the machine translation of the sentence, and the edition's paragraph next to it.

## 2026-12-08 build step, translation in the reader

- `python -m knj.build BOOK_DIR` prepares a book from what is in its directory. Steps, each skipped when already done:
  - timings (was `knj.align`, still works alone),
  - the published translation named in `book.toml` (`edition = "NAME.txt"`, a text file in the book directory),
  - machine translation of every sentence.
- A step that cannot run (missing dependency group, language not downloaded) is reported and the others still run.
- Sidecars per chapter: `NAME.edition.json` (paragraphs) and `NAME.mt.json` (sentences). Same format: word ranges and their text, tied to the text by its hash.
  - The reader ignores a sidecar made for another text.
- The edition is matched over all chapters as one text, then cut per chapter. Paragraphs without a match fall back to machine translation.
- `book.toml` has `target` for the language to translate into. Default `en`.
- macOS helper: `knj/helper.swift`, built on first use by `knj/lookup.py`. JSON lines over a pipe, one request at a time.
  - `en` means whichever English is downloaded.
  - Dictionaries are chosen by their languages, not by name. First the ones enabled in Dictionary.app.
  - A bilingual dictionary holds both directions. For French words that are also English words ("pour", "on") it returned the English entry. Fixed by reading the direction from the entry markup. This only works for the Oxford dictionaries.
  - Up to 3 entries per word (avions: avion, avoir).
- Reader:
  - `tab` toggles the sidebar. The current stretch is bright, the rest dim, and it stays on the row of the cursor.
  - `s` translates the sentence under the cursor, `d` looks up the word, `v` selects words and `s` translates them.
  - The answer is an overlay on the half of the screen away from the cursor. `j`/`k` scroll it, any other key closes it.
  - A sentence shows its machine translation and, when there is an edition, the edition's paragraph.
  - A word shows the bilingual entry and the definition in the book's language. Machine translation only when no dictionary translates it.
  - Lookups run in a worker thread. A late answer to an earlier lookup is dropped.
- Sentence text now includes its punctuation the right way round (`Doc.cut`): closing quotes stay with their sentence, also the French ` »`.
- Built: `books/ru_picnic_arestovich` (Bormashenko 2012 plus machine translation) and the French sample books (machine translation).
  - Roadside Picnic: 2 min 46 s in all. Edition about 40 s, 1498 of 1500 paragraphs found. Machine translation about 2 min for 5,213 sentences.
  - A second run does nothing and takes under 0.1 s.
- Checked: missing edition file, language pair not downloaded, text changed after the build. Each is reported or rebuilt, nothing crashes.
- Tested by driving the reader in tmux. Not read through by a person yet.

## 2026-12-08 Le Petit Prince full book

- Book entry: `books/fr_petit_prince_kokoro_ff_siwis/`. Dedication plus 27 chapters, audio from `samples/book_fr_petit_prince_kokoro_ff_siwis/`.
  - Audio converted m4a to opus 48k, 39 MB.
  - Text split from `texts/st_exupery_le_petit_prince.txt` by a one-off script, not in the repo. No chapter headings, as in the audio.
  - Paragraphs cut by a page break are joined, like the ch. 1 sample. Line-end hyphens joined unless a clitic or a known compound.
- No published translation: machine translation only.
- Single-chapter sample books removed from `books/`. Their recordings stay in `samples/`.
- Build: 3 min 12 s in all. 92 of 15,219 words not found, single short words, plus one run of spelled-out numbers in ch. 13.

## 2026-12-08 sync bug, shortcuts

- Reported: the highlight was suddenly more than a paragraph off the audio, also after seeking. Reopening the book fixed it.
- Cause: `t`, left over from the sync test, swapped the aligned timings for the letter-count guess.
  - One press reproduces all of it (about 55 words off). Not proven that it was pressed, nothing else reproduces it.
- Ruled out: libsndfile seeks (4000 random seeks land on the exact samples), the player clock, every other key (random keys, muted).
- Removed from the reader: `t`, the `+`/`-` offset, the guessed timings (`timing.interpolate`), the debug fields in the status bar.
- A chapter has one timing, the one in its file. A book that is not fully aligned does not open, the menu says how to build it.
- Keys are one table, `Reader.commands`: key, name, action. Nothing is bound anywhere else.
- `:` opens the command palette, which lists that table. Typing narrows it, enter runs the command.
- Changed keys: `K` looks up the word (was `d`), `]]` and `[[` change chapter (were `]` and `[`). `e` and `^` are gone.
- Arrows still move the audio by sentence and paragraph.
- The key that closes a popup is no longer also run as a command.
- Status bar: title, chapter, time, then hints for the main keys.
- Proposed, not decided: one object that owns the player and the timing and only speaks word indices.
- Tested by driving the reader in tmux with the output muted. Not used by a person yet.

## Open

- OmniVoice is too slow: about 8 h for a 10 h book.
- Supertonic measured 6x, vendor claims 167x. Not looked into yet.
- Silero pace: `rate="slow"` works (about 23% longer audio). Not listened to yet.
- Aligned starts are late by 30-65 ms. Fix in the aligner (snap to onset) or keep a lead offset.
- Numbers are aligned as a wildcard. Not checked on number-heavy text.
- Roadside Picnic full book in `samples/book_*` has no chapter texts, so it is not playable. The generator should write book directories.
- Translation matching works on one book (Russian). Not tried on French, no review file yet. Plan in `PLAN_TRANSLATION_MATCHING.md`.
- Sentences are split at every `.`, `!`, `?`, so `— Привет! — сказал он.` is two. Each half is translated alone.
- `q` pressed twice quickly in a book leaves a blank screen (both screens are popped). `ctrl+q` gets out.
- Words without a pin next to a long insert can land inside it. Seen in the test with an intro before the title.
- The reader does not show text that was not found any differently.
- Fault tolerance is only tested with synthetic faults. No narration with real gaps tried yet.
