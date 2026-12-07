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

## Open

- OmniVoice is too slow: about 8 h for a 10 h book.
- Supertonic measured 6x, vendor claims 167x. Not looked into yet.
- Silero pace: `rate="slow"` works (about 23% longer audio). Not listened to yet.
- Aligned starts are late by 30-65 ms. Fix in the aligner (snap to onset) or keep a lead offset.
- Numbers are aligned as a wildcard. Not checked on number-heavy text.
- Full books in `samples/book_*` have no chapter texts, so they are not playable. The generator should write book directories.
- Translation approach (on device or free API) is the next discussion.
- Translation matching works on one book (Russian). Not tried on French, and no review file or sidecar yet. Plan in `PLAN_TRANSLATION_MATCHING.md`.
- Words without a pin next to a long insert can land inside it. Seen in the test with an intro before the title.
- The reader does not show text that was not found any differently.
- Fault tolerance is only tested with synthetic faults. No narration with real gaps tried yet.
