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

Cloud:

- Anthropic has no TTS.
- OpenAI TTS is API only, paid, not in the team plan. Its TTS models shut down 2027-01-06.
- Not used.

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

## Open

- OmniVoice is too slow: about 8 h for a 10 h book.
- Supertonic measured 6x, vendor claims 167x. Not looked into yet.
- Silero pace: `rate="slow"` works (about 23% longer audio). Not listened to yet.
