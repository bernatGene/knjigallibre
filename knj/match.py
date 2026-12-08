"""Match the paragraphs of a text to the paragraphs of its translation, keeping the order of both.

usage: python -m knj.match SOURCE.txt TARGET.txt OUT.json
"""

import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np
from sentence_transformers import SentenceTransformer

MODEL = "sentence-transformers/LaBSE"


def paragraphs(raw: str) -> list[str]:
    lines = raw.splitlines()
    if not any(not line or line[0].isspace() for line in lines):
        return [" ".join(line.split()) for line in lines]
    out = []
    fresh = True
    for line in lines:
        if not line.strip():
            fresh = True
            continue
        if fresh or line[0].isspace():
            out.append(line)
        else:
            out[-1] += " " + line
        fresh = False
    return [" ".join(p.split()) for p in out]


def chunks(paragraph: str, size: int) -> list[str]:
    out = []
    for sentence in re.split(r"(?<=[.!?…])\s+", paragraph):
        if out and len(out[-1]) + len(sentence) < size:
            out[-1] += " " + sentence
        else:
            out.append(sentence)
    return out


def embed(model: SentenceTransformer, paragraphs: list[str], merge: int = 4, size: int = 400) -> dict:
    """Unit vectors for every run of 1..merge consecutive paragraphs, as {run length: rows by first paragraph}."""
    merge = min(merge, len(paragraphs))
    runs = {
        (i, a): " ".join(paragraphs[i : i + a]) for a in range(1, merge + 1) for i in range(len(paragraphs) - a + 1)
    }
    # a short run is embedded as one text, which is much closer to its translation than the average of its parts;
    # a run longer than the model's input window has to be a sum of pieces anyway
    pieces = {key: chunks(text, size) for key, text in runs.items() if key[1] == 1 or len(text) < size}
    unique = list({chunk for group in pieces.values() for chunk in group})
    vector = dict(zip(unique, model.encode(unique, batch_size=64, normalize_embeddings=True)))
    sums = {key: sum(len(chunk) * vector[chunk] for chunk in group) for key, group in pieces.items()}
    out = {}
    for a in range(1, merge + 1):
        rows = [sums.get((i, a)) for i in range(len(paragraphs) - a + 1)]
        rows = [sum(sums[k, 1] for k in range(i, i + a)) if row is None else row for i, row in enumerate(rows)]
        out[a] = np.stack(rows) / np.linalg.norm(rows, axis=1, keepdims=True)
    return out


def match(xs: dict, ys: dict, skip: float = 0.01, stay: float = 0.5, merged: float = 0.1) -> tuple[list[tuple], float]:
    """Best in-order pairing of two books given as embed() vectors.

    skip: how often a stretch without a counterpart starts. stay: how often it goes on for one more paragraph.
    merged: how often a pairing takes in one more paragraph.
    Returns beads (src_start, src_end, tgt_start, tgt_end, score) and the score halfway between a random pair
    and a true pair. A bead with an empty side is a stretch left unmatched; its score is None.
    """
    n, m = len(xs[1]), len(ys[1])
    # short generic paragraphs ("Yes.") are close to everything, so take out how close each one is to the
    # other book on average
    x_mean, y_mean = xs[1].mean(axis=0), ys[1].mean(axis=0)
    x_bias = {a: x @ y_mean / 2 for a, x in xs.items()}
    y_bias = {b: y @ x_mean / 2 for b, y in ys.items()}

    # the scale is read off the two books: random pairs show how unrelated text scores, and since most
    # paragraphs have a counterpart, a paragraph's closest one on the other side shows how a true pair scores
    rng = np.random.default_rng(0)
    i, j = rng.integers(n, size=100_000), rng.integers(m, size=100_000)
    null = np.einsum("ij,ij->i", xs[1][i], ys[1][j]) - x_bias[1][i] - y_bias[1][j]
    rows = rng.choice(n, size=min(n, 1000), replace=False)
    true = np.median((xs[1][rows] @ ys[1].T - x_bias[1][rows, None] - y_bias[1]).max(axis=1))
    middle = float(null.mean() + true) / 2
    # log odds of "translation of each other" against "unrelated", for two bell curves of the same width
    slope = (true - null.mean()) / null.var()

    moves = [(1, b) for b in ys] + [(a, 1) for a in xs if a > 1]
    src_gap, tgt_gap = len(moves), len(moves) + 1
    ramp = np.log(stay) * np.arange(m + 1)
    best = np.zeros((n + 1, m + 1), dtype=np.float32)
    best[0, 1:] = np.log(skip) + ramp[:-1]
    back = np.full((n + 1, m + 1), tgt_gap, dtype=np.uint8)
    length = np.zeros((n + 1, m + 1), dtype=np.uint16)
    length[0] = np.arange(m + 1)
    down = np.full(m + 1, -np.inf, dtype=np.float32)
    down_length = np.zeros(m + 1, dtype=np.uint16)
    for i in range(1, n + 1):
        opened, extended = best[i - 1] + np.log(skip), down + np.log(stay)
        down_length = np.where(extended > opened, down_length + 1, 1)
        down = np.maximum(opened, extended)
        cand = np.full((len(moves) + 1, m + 1), -np.inf, dtype=np.float32)
        cand[src_gap] = down
        for k, (a, b) in enumerate(moves):
            if a > i:
                continue
            score = ys[b] @ xs[a][i - a] - x_bias[a][i - a] - y_bias[b]
            cand[k, b:] = best[i - a, : m + 1 - b] + slope * (score - middle) + (a + b - 2) * np.log(merged)
        row = cand.max(axis=0)
        # a target gap ending at j that started after k: row[k] + log(skip) + (j - k - 1) * log(stay), best k < j
        shifted = row - ramp
        peak = np.maximum.accumulate(shifted)
        start = np.maximum.accumulate(np.where(shifted == peak, np.arange(m + 1), 0))
        across = np.full(m + 1, -np.inf, dtype=np.float32)
        across[1:] = peak[:-1] + ramp[:-1] + np.log(skip)
        best[i] = np.maximum(row, across)
        back[i] = np.where(across > row, tgt_gap, cand.argmax(axis=0))
        length[i, 1:] = np.arange(1, m + 1) - start[:-1]
        length[i] = np.where(back[i] == tgt_gap, length[i], down_length)

    beads = []
    i, j = n, m
    while i or j:
        k, gap = back[i, j], int(length[i, j])
        a, b = (gap, 0) if k == src_gap else (0, gap) if k == tgt_gap else moves[k]
        i, j = i - a, j - b
        score = float(xs[a][i] @ ys[b][j] - x_bias[a][i] - y_bias[b][j]) if a and b else None
        beads.append((i, i + a, j, j + b, score))
    return beads[::-1], middle


def main() -> None:
    source, target, out = map(Path, sys.argv[1:4])
    model = SentenceTransformer(MODEL)
    src = paragraphs(source.read_text(encoding="utf-8"))
    tgt = paragraphs(target.read_text(encoding="utf-8"))
    t0 = time.perf_counter()
    x, y = embed(model, src), embed(model, tgt)
    t1 = time.perf_counter()
    beads, middle = match(x, y)
    t2 = time.perf_counter()
    data = {"model": MODEL, "source": str(source), "target": str(target), "middle": middle, "beads": beads}
    out.write_text(json.dumps(data))
    shapes = Counter((s1 - s0, t1 - t0) for s0, s1, t0, t1, score in beads if score is not None)
    print(f"{len(src)} x {len(tgt)} paragraphs, embedded in {t1 - t0:.1f}s, matched in {t2 - t1:.1f}s")
    print(f"middle {middle:.3f}, beads by shape: {sorted(shapes.items())}")


if __name__ == "__main__":
    main()
