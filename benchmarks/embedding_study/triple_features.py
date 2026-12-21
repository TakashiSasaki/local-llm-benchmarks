"""Fixed projections or exact inner products for a set of ordered triples."""

from functools import lru_cache

import numpy as np

from path_cases import clean, render
from path_metrics import unit
from triple_cases import SLOTS


@lru_cache(maxsize=4)
def projection(seed, d):
    gen = np.random.default_rng(seed)
    return tuple(gen.standard_normal((d, d)) for _ in range(3))


def inputs(rows, lookup):
    rows = clean(rows)
    if any(len(row) != 3 for row in rows):
        raise ValueError("Three fields per row required")
    phrases = unit(np.stack([lookup[render(r, "words")] for r in rows]))
    names = list(dict.fromkeys(s for row in rows for s in row))
    ids = {s: i for i, s in enumerate(names)}
    index = np.array([[ids[s] for s in row] for row in rows])
    table = unit(np.stack([lookup[s] for s in names]))
    return unit(phrases.mean(axis=0)), table, index


def normalize_or_zero(v):
    return unit(v) if np.linalg.norm(v) > 1e-12 else np.zeros_like(v)


def encode(phrase, table, index, seed):
    maps = projection(seed, table.shape[1])
    x = [(table @ u)[index[:, i]] for i, u in enumerate(maps)]
    pairs = np.concatenate([(x[i] * x[j]).mean(axis=0) for i, j in SLOTS])
    a, b, c = [v - v.mean(axis=0) for v in x]
    raw = (a * b * c).mean(axis=0)
    triple = normalize_or_zero(raw)
    return {
        "phrases": phrase,
        "pairs": normalize_or_zero(pairs),
        "triple": triple,
        "combined": unit(np.concatenate([phrase, triple])),
    }, float(np.linalg.norm(raw))


def centered(table, index):
    values = table[index]
    return values - values.mean(axis=0, keepdims=True)


def inner(a, b):
    # <mean_i a_i1 (x) a_i2 (x) a_i3, mean_j b_j1 (x) b_j2 (x) b_j3>
    product = np.ones((len(a), len(b)))
    for k in range(3):
        product *= a[:, k] @ b[:, k].T
    return float(product.mean())


def explicit(a):
    if a.shape[2] > 24:
        raise ValueError("Direct cross-check only for small dimensions")
    return np.einsum("ij,ik,il->jkl", a[:, 0], a[:, 1], a[:, 2]) / len(a)
