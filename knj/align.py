"""Alignment of a text to its narration, independent of the TTS model.

The narration may add or leave out parts: words that are not found in the audio advance at the narrator's pace
from the last found word and wait for the next one, or are skipped when there is no audio left for them.

usage: python -m knj.align BOOK_DIR  (aligns the chapters that have no timing file yet)
"""

import math
import subprocess
import sys
import time
import unicodedata
from bisect import bisect_left
from itertools import pairwise
from pathlib import Path

import numpy as np
import torch
import torchaudio
import uroman

from knj import book, timing
from knj.doc import Doc

BUNDLE = torchaudio.pipelines.MMS_FA
HOP = 320  # samples per emission frame at 16 kHz
WINDOW = 1500 * HOP
CONTEXT = 100 * HOP
K_MIN, K_MAX = 5, 12
MIN_FRAMES = 1.5  # per letter; nobody reads faster than this
MAX_WORDS = 20  # between two pins; more than this and the audio is not following the text there
LONG = 500  # frames beyond what the text needs; more than this and something else is spoken there too


def emissions(model, wav: torch.Tensor, device: str) -> torch.Tensor:
    out = []
    for start in range(0, len(wav), WINDOW):
        lead = min(start, CONTEXT)
        chunk = wav[start - lead : start + WINDOW + CONTEXT]
        with torch.inference_mode():
            em, _ = model(chunk.unsqueeze(0).to(device))
        first = lead // HOP
        keep = -(-min(WINDOW, len(wav) - start) // HOP)
        out.append(em[0, first : first + keep].cpu())
    return torch.cat(out)


def romanize(words: list[str]) -> list[str]:
    roman = uroman.Uroman()
    alphabet = set(BUNDLE.get_labels(star=None)) - {"-"}
    out = []
    for word in words:
        s = roman.romanize_string(word).lower().replace("’", "'")
        s = unicodedata.normalize("NFKD", s)
        # anything the model has no letters for (digits, symbols) becomes the wildcard token
        out.append("".join(c for c in s if c in alphabet) or "*")
    return out


def kmers(x: np.ndarray, k: int) -> np.ndarray:
    n = len(x) - k + 1
    codes = np.zeros(n, dtype=np.int64)
    for d in range(k):
        codes = codes * 32 + x[d : d + n]
    return codes


def chain(a: np.ndarray, b: np.ndarray, k: int) -> list[tuple[int, int]]:
    """Where the k-mers that occur once in a and once in b are, as the longest subset in the same order in both."""
    ua, ia, na = np.unique(kmers(a, k), return_index=True, return_counts=True)
    ub, ib, nb = np.unique(kmers(b, k), return_index=True, return_counts=True)
    _, xa, xb = np.intersect1d(ua[na == 1], ub[nb == 1], assume_unique=True, return_indices=True)
    i, j = ia[na == 1][xa], ib[nb == 1][xb]
    order = np.argsort(i)
    i, j = i[order].tolist(), j[order].tolist()
    tails, tail_at, prev = [], [], []
    for n, v in enumerate(j):
        p = bisect_left(tails, v)
        if p == len(tails):
            tails.append(v)
            tail_at.append(n)
        else:
            tails[p] = v
            tail_at[p] = n
        prev.append(tail_at[p - 1] if p else -1)
    out = []
    n = tail_at[-1] if tail_at else -1
    while n >= 0:
        out.append((i[n], j[n]))
        n = prev[n]
    return out[::-1]


def anchors(a: np.ndarray, b: np.ndarray, i0: int, i1: int, j0: int, j1: int, out: list[tuple[int, int, int]]) -> None:
    """Appends the runs (i, j, length) where a[i0:i1] and b[j0:j1] agree, in order."""
    size = min(i1 - i0, j1 - j0)
    # long enough that two unrelated stretches of this size are not expected to share a k-mer by chance
    k = min(max(math.ceil(math.log(100 * max(i1 - i0, 1) * max(j1 - j0, 1), 16)), K_MIN), K_MAX)
    if k > size:
        return
    runs = []
    for i, j in chain(a[i0:i1], b[j0:j1], k):
        i, j = i + i0, j + j0
        if runs:
            ri, rj, length = runs[-1]
            if i - j == ri - rj and i <= ri + length:
                runs[-1] = (ri, rj, i + k - ri)
                continue
            if i < ri + length or j < rj + length:
                continue
        runs.append((i, j, k))
    if not runs:
        return
    # shorter k-mers are unique inside the gaps between the runs, so look there again
    pi, pj = i0, j0
    for i, j, length in runs:
        anchors(a, b, pi, i, pj, j, out)
        out.append((i, j, length))
        pi, pj = i + length, j + length
    anchors(a, b, pi, i1, pj, j1, out)


def fit(emission: torch.Tensor, tokens: list[list[int]]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Start and end frame of each word, and whether the word was found in the audio.

    A word that was not found advances at the narrator's pace from the last pin, for as long as there is audio
    before the next one.
    """
    # the letters the model hears on its own, each with the frame it starts at
    best = emission[:, :-1].argmax(1).numpy()
    onsets = np.flatnonzero(np.diff(best, prepend=-1))
    onsets = onsets[best[onsets] != 0]
    read = np.array([t for word in tokens for t in word])
    first = np.cumsum([0] + [len(word) for word in tokens])
    runs = []
    anchors(best[onsets], read, 0, len(onsets), 0, len(read), runs)
    # a word that starts inside a run is pinned to the frame where its first letter is heard
    pins = [(0, 0)]
    for i, j, length in runs:
        for w in range(bisect_left(first, j), bisect_left(first, j + length)):
            pins.append((w, int(onsets[i + first[w] - j])))
    pins.append((len(tokens), len(emission)))

    # frames per letter, pauses between words included
    pace = sum(onsets[i + length - 1] - onsets[i] for i, _, length in runs) / max(sum(n - 1 for _, _, n in runs), 1)
    aligner = BUNDLE.get_aligner()
    star = emission.shape[1] - 1
    starts, ends = np.zeros(len(tokens)), np.zeros(len(tokens))
    found = np.zeros(len(tokens), dtype=bool)
    for (w0, f0), (w1, f1) in pairwise(pins):
        if w0 == w1:
            continue
        flat = read[first[w0] : first[w1]]
        need = max(len(flat) + (flat[1:] == flat[:-1]).sum(), MIN_FRAMES * len(flat))
        if w1 - w0 > MAX_WORDS or need > f1 - f0:
            marks = f0 + (first[w0 : w1 + 1] - first[w0]) * pace
            starts[w0:w1], ends[w0:w1] = np.minimum(marks[:-1], f1), np.minimum(marks[1:], f1)
            continue
        # a wildcard after each word takes what is spoken there besides the text
        loose = f1 - f0 > need + LONG
        words = [word + [star] for word in tokens[w0:w1]] if loose else tokens[w0:w1]
        for w, spans in enumerate(aligner(emission[f0:f1], words), w0):
            starts[w], ends[w] = f0 + spans[0].start, f0 + spans[-1 - loose].end
        found[w0:w1] = True
    return starts, ends, found


def align(model, device: str, doc: Doc, audio: Path) -> timing.Timing:
    rate = BUNDLE.sample_rate
    cmd = ["ffmpeg", "-v", "error", "-i", str(audio), "-f", "s16le", "-ac", "1", "-ar", str(rate), "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    wav = torch.from_numpy(np.frombuffer(raw, dtype=np.int16).copy()).float() / 32768
    emission = emissions(model, wav, device)
    tokens = BUNDLE.get_tokenizer()(romanize([doc.word(i) for i in range(len(doc.words))]))
    starts, ends, found = fit(emission, tokens)
    frame = HOP / rate
    edges = np.flatnonzero(np.diff(found, prepend=True, append=True)).tolist()
    unmatched = list(zip(edges[::2], edges[1::2]))
    return timing.Timing("mms_fa", (starts * frame).tolist(), (ends * frame).tolist(), unmatched)


def run(path: Path) -> None:
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    model = BUNDLE.get_model(with_star=True).to(device).eval()
    for chapter in book.load(path).chapters:
        if chapter.timing.exists():
            continue
        doc = Doc.load(chapter.text)
        t0 = time.perf_counter()
        result = align(model, device, doc, chapter.audio)
        elapsed = time.perf_counter() - t0
        timing.save(chapter.timing, doc, result)
        missed = sum(b - a for a, b in result.unmatched)
        print(
            f"{chapter.audio.name}: {len(doc.words)} words, {missed} not found, "
            f"{result.ends[-1]:.0f}s of audio aligned in {elapsed:.1f}s"
        )
        for a, b in result.unmatched:
            if b - a < 3:
                continue
            start, end = doc.words[a][0], doc.words[b - 1][1]
            excerpt = (
                doc.text[start:end]
                if end - start < 70
                else f"{doc.text[start : start + 30]} … {doc.text[end - 30 : end]}"
            )
            print(f"  text not found: {b - a} words at {result.starts[a]:.0f}s: {excerpt!r}")
        for i in range(len(doc.words) - 1):
            if result.starts[i + 1] - result.ends[i] > 5:
                print(
                    f"  audio not in the text: {result.ends[i]:.0f}s to {result.starts[i + 1]:.0f}s, after {doc.word(i)!r}"
                )


def main() -> None:
    run(Path(sys.argv[1]))


if __name__ == "__main__":
    main()
