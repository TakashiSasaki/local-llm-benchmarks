"""A path-content vector and a separate feature for directory–leaf associations."""

from collections import defaultdict
from functools import lru_cache
from hashlib import sha256
import json

import numpy as np

from path_metrics import unit
from relation_cases import full_name, stem


@lru_cache(maxsize=32)
def projections(seed, dimension):
    # Independent projections preserve directionality in the elementwise product.
    rng = np.random.default_rng(seed)
    return tuple(rng.standard_normal((dimension, dimension)) for _ in range(2))


@lru_cache(maxsize=4096)
def prefix_sign(prefix, seed, dimension):
    key = json.dumps([seed, list(prefix)], ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    value = int.from_bytes(sha256(key).digest()[:8], "little")
    return np.random.default_rng(value).choice([-1.0, 1.0], size=dimension)


class AssociationEncoder:
    """Each key in the embedding lookup is a complete path or a single component."""

    def __init__(self, raw, seed=12021):
        self.raw = raw
        self.seed = seed
        self.dimension = len(next(iter(raw.values())))
        words = [w for w in raw if not w.startswith("/")]
        x = unit(np.stack([raw[w] for w in words]))
        left, right = projections(seed, self.dimension)
        self.left = dict(zip(words, x @ left, strict=True))
        self.right = dict(zip(words, x @ right, strict=True))

    def encode(self, paths):
        rows = list(dict.fromkeys(tuple(row) for row in paths))
        if not rows or any(not row or any(not x or "/" in x for x in row) for row in rows):
            raise ValueError("Expected nonempty ordered path components")
        whole = unit(np.mean([self.raw[full_name(row)] for row in rows], axis=0, dtype=np.float64))
        components = []
        edges = []
        families = defaultdict(list)
        for row in rows:
            leaf = stem(row[-1])
            parts = (*row[:-1], leaf)
            components.extend(self.raw[x] for x in parts)
            for i, name in enumerate(row[:-1]):
                edges.append(self.left[name] * self.right[parts[i + 1]])
                families[row[:i]].append((name, leaf))

        votes = []
        for prefix, pairs in families.items():
            if len({x for x, _ in pairs}) <= 1 or len({y for _, y in pairs}) <= 1:
                continue
            x = np.stack([self.left[u] for u, _ in pairs])
            y = np.stack([self.right[v] for _, v in pairs])
            covariance = ((x - x.mean(axis=0)) * (y - y.mean(axis=0))).mean(axis=0)
            if np.linalg.norm(covariance) > 1e-12:
                votes.append(unit(covariance) * prefix_sign(prefix, self.seed, self.dimension))
        zero = np.zeros(self.dimension)
        avg = np.mean(votes, axis=0) if votes else zero
        relation = unit(avg) if np.linalg.norm(avg) > 1e-12 else zero
        return {
            "path_mean": whole,
            "components": unit(np.mean(components, axis=0, dtype=np.float64)),
            "adjacent": unit(np.mean(edges, axis=0)) if edges else zero,
            "association": relation,
            "combined": unit(np.concatenate([whole, relation])),
        }
