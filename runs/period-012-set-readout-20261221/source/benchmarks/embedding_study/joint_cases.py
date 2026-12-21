"""Two independent binary choices within a single 100-path set."""

from collections import defaultdict
import random
import numpy as np

from path_cases import inventory, clean
from path_metrics import read, unit
from relation_cases import specifications, texts, stem
from relation_embedding import AssociationEncoder, prefix_sign, projections


def build_joint(root, seed):
    folder = root / "datasets/path-sets"
    original = read(folder / "v1/senses.json")["words"]
    alternative = read(folder / "joint-v1/clues.json")["words"]
    colors = read(folder / "v1/topics.json")["colors"]
    rng = random.Random(seed)
    if list(original) != list(alternative):
        raise ValueError("Sense order mismatch")
    noise = [("other", colors[i % 10], f"note{i}.txt") for i in range(88)]
    names = {}
    path_index = {}
    records = []

    def add(meta, rows, ordering):
        target = ("data", "red", meta["word"] + ".txt")
        if len(set(rows)) != 100:
            raise ValueError("A joint fixture needs 100 different files")
        records.append(
            {
                **meta,
                "order": ordering,
                "target": rows.index(target),
                "ids": [path_index.setdefault(p, len(path_index)) for p in rows],
                "texts": [names.setdefault(x, len(names)) for x in texts(rows)],
            }
        )

    for tag, variants in specifications(root):
        if tag["depth"] != 3 or tag["layout"] != "only" or tag["split"] == "original":
            continue
        i = tag["pair"]
        word = list(original)[i]
        previous = set()
        for form in ("original", "alias"):
            clues = [s[1] for s in original[word]] if form == "original" else alternative[word]
            vocab = set(clues[0] + clues[1])
            if len(vocab) != 8 or previous & vocab or word in vocab:
                raise ValueError("Cues must change across the two forms")
            previous = vocab
            before = None
            for side in (0, 1):
                for binding in (0, 1):
                    label = ("AB" if form == "original" else "PQ")[binding]
                    rows = [("data", "red", word + ".txt")]
                    rows += [("data", "red", x + ".txt") for x in clues[side]]
                    rows += [("data", "blue", "sample.txt")]
                    rows += [("data", "blue", x + ".txt") for x in clues[1 - side]]
                    rows += variants[label] + noise
                    if before is None:
                        before = inventory(rows)
                    if inventory(rows) != before:
                        raise ValueError("Different component inventory within a four-way choice")
                    meta = {
                        "split": tag["split"],
                        "pair": i,
                        "word": word,
                        "form": form,
                        "side": side,
                        "binding": binding,
                    }
                    add(meta, rows, "base")
                    if i in (0, 11) and form == "original" and side == binding == 0:
                        add(meta, rows[::-1], "reverse")
                        add(meta, rng.sample(rows, len(rows)), "shuffle")
                        add(meta, rows + [rows[0]], "duplicate")
    if len(records) != 204:
        raise ValueError("Expected 192 measurements and 12 controls")
    return {
        "paths": [list(p) for p in path_index],
        "texts": list(names),
        "records": records,
        "words": original,
    }


def paths_from(index, r):
    return [tuple(index["paths"][i]) for i in r["ids"]]


def contextual_votes(encoder, rows, stems):
    names = [stem(p[-1]) for p in rows]
    right = unit(stems) @ projections(encoder.seed, encoder.dimension)[1]
    groups = defaultdict(list)
    for i, row in enumerate(rows):
        for j, part in enumerate(row[:-1]):
            groups[row[:j]].append((part, i))
    votes = []
    for prefix, group in groups.items():
        if len({p for p, i in group}) == 1 or len({names[i] for p, i in group}) == 1:
            continue
        x = np.stack([encoder.left[p] for p, i in group])
        y = right[[i for p, i in group]]
        cov = ((x - x.mean(axis=0)) * (y - y.mean(axis=0))).mean(axis=0)
        if np.linalg.norm(cov) > 1e-12:
            votes.append(unit(cov) * prefix_sign(prefix, encoder.seed, encoder.dimension))
    center = np.mean(votes, axis=0) if votes else np.zeros(encoder.dimension)
    return unit(center) if np.linalg.norm(center) > 1e-12 else np.zeros(encoder.dimension)


def features(paths, lookup, stems, seed=12021):
    rows = clean(paths)
    if len(rows) != len(stems):
        raise ValueError("Expected one contextual file stem per unique path")
    encoder = AssociationEncoder(lookup, seed)
    flat = encoder.encode(rows)
    contextual = contextual_votes(encoder, rows, stems)
    return {
        "path_mean": flat["path_mean"],
        "association": flat["association"],
        "combined": flat["combined"],
        "context_association": contextual,
        "context_combined": unit(np.concatenate([flat["path_mean"], contextual])),
    }


def delta_code(keys, vectors, decode=False):
    # Repeated names incur only a small floating-point residual. First occurrences are literal.
    reference = {}
    result = np.empty_like(vectors, dtype=np.uint32)
    if len(keys) != len(vectors):
        raise ValueError("Damaged vector inventory")
    raw = vectors.view(np.uint32)
    for i, k in enumerate(keys):
        previous = reference.get(k)
        if previous is None:
            reference[k] = raw[i]
            result[i] = raw[i]
        else:
            result[i] = np.bitwise_xor(raw[i], previous)
    return result.view(np.float32) if decode else result
