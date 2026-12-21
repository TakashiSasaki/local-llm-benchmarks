"""Offline metrics for ordered-component sets. All distances are computed in float64."""

import csv
import hashlib
import io
import itertools
import json
from collections import defaultdict
from pathlib import Path

import numpy as np


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def unit(x):
    x = np.asarray(x, dtype=np.float64)
    length = np.linalg.norm(x, axis=-1, keepdims=True)
    if np.any(length < 1e-15) or not np.all(np.isfinite(length)):
        raise ValueError("Invalid or zero vector")
    return x / length


def distance(x, y):
    return float(np.linalg.norm(np.asarray(x, dtype=np.float64) - np.asarray(y, dtype=np.float64)))


def cosine(x, y):
    return float(np.clip(unit(x) @ unit(y), -1.0, 1.0))


def summary_pair(a, b, p, q, threshold):
    # Difference-of-differences removes a common preference for one paraphrase.
    a, b, p, q = unit(np.stack([a, b, p, q]))
    ap, aq, bp, bq = map(float, (a @ p, a @ q, b @ p, b @ q))
    ab, pq = a - b, p - q
    m1, m2 = ap - aq, bq - bp
    numerical_floor = 1e-12
    return {
        "a_match": ap,
        "a_foil": aq,
        "b_match": bq,
        "b_foil": bp,
        "a_margin": ap - aq,
        "b_margin": bq - bp,
        "mean_margin": (ap - aq + bq - bp) / 2,
        "both": int(min(ap - aq, bq - bp) > threshold),
        "directions": int(ap - aq > threshold) + int(bq - bp > threshold),
        "both_sign": int(min(m1, m2) > numerical_floor),
        "paired_preference": int((m1 + m2) / 2 > threshold),
        "paired_sign": int((m1 + m2) / 2 > numerical_floor),
        "candidate_bias": (m1 - m2) / 2,
        "source_l2": distance(a, b),
        "candidate_l2": distance(p, q),
        "contrast_cos": cosine(ab, pq) if min(np.linalg.norm(ab), np.linalg.norm(pq)) > 1e-6 else None,
    }


def write_table(rows):
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue().encode("utf-8")


def groups_by(rows, *keys):
    grouped = defaultdict(list)
    for row in rows:
        grouped[tuple(row[k] for k in keys)].append(row)
    return grouped


def aggregation(rows, keys, counters, metrics):
    grouped = groups_by(rows, *keys)
    for values, group in grouped.items():
        row = dict(zip(keys, values, strict=True))
        row["pairs"] = len(group)
        for field in counters:
            row[field] = sum(x[field] for x in group)
        for field in metrics:
            vec = [x[field] for x in group if x[field] is not None]
            row["median_" + field] = float(np.median(vec)) if vec else None
        yield row


def centered_retrieval(matrix):
    # Subtract candidate-specific offsets for a diagnostic paired assignment score.
    return (
        matrix - matrix.mean(axis=0, keepdims=True) - matrix.mean(axis=1, keepdims=True) + matrix.mean()
    )


def retrieval_metrics(matrix, eps):
    rows = np.arange(len(matrix))
    target = matrix.diagonal()
    others = matrix.copy()
    others[rows, rows] = -np.inf
    delta = target - others.max(axis=1)
    ranks = 1 + (others >= target[:, None] - eps).sum(axis=1)
    return {
        "strict_top1": int(np.sum(delta > eps)),
        "best_top1": int(np.sum(delta > 0)),
        "mrr": float(np.mean(1 / ranks)),
        "median_margin": float(np.median(delta)),
    }


def branches(senses, layers, tag, ref, final, hidden, hidden_ref, eps):
    item = summary_pair(final[0], final[1], ref[0], ref[1], eps)
    senses.append({**tag, **item})
    if hidden is None:
        return
    z = unit(hidden)
    scores = np.einsum("ald,bld->abl", z, hidden_ref)
    for layer in range(z.shape[1]):
        a, b = scores[0, :, layer]
        p, q = scores[1, :, layer]
        layers.append(
            {
                **tag,
                "layer": layer + 1,
                "target_l2": distance(z[0, layer], z[1, layer]),
                "relative_l2": distance(hidden[0, layer], hidden[1, layer])
                / np.linalg.norm(hidden[0, layer]),
                "a_margin": a - b,
                "b_margin": q - p,
                "mean_margin": (a - b + q - p) / 2,
            }
        )


def tree_metrics(rows, vectors, centroid, base, native, eps):
    a = base["base"]
    perms = [i for k, i in base.items() if k in ("base", "reverse") or k.startswith("shuffle")]
    order = max(distance(vectors[x], vectors[y]) for x, y in itertools.combinations(perms, 2))
    v = vectors[a]
    result = {
        **rows,
        "orders": len(perms),
        "outer_max": order,
        "duplicate_l2": distance(v, vectors[base["duplicate"]]) if "duplicate" in base else None,
        "centroid_norm": float(np.linalg.norm(centroid)),
        "centroid_cos": cosine(v, centroid),
        "centroid_l2": distance(v, unit(centroid)),
        "centroid_raw_l2": distance(v, centroid),
        "native_cos": cosine(v, native[a]),
        "native_l2": distance(v, native[a]),
        "native_order_mean_cos": cosine(v, np.mean([native[j] for j in perms], axis=0)),
        "native_order_mean_l2": distance(v, unit(np.mean([native[j] for j in perms], axis=0))),
    }
    for key in ("pair", "fifth", "rotate", "inside", "rename", "remove"):
        d = distance(v, vectors[base[key]]) if key in base else None
        result[key + "_l2"] = d
        result[key + "_above_noise"] = int(d > max(eps, order)) if d is not None else None
    return result


def pool_tables(method, pool, ids, vectors, index, native, singles, labels, eps, tol):
    trees, bindings, themes, membership = [], [], [], []
    by_case = defaultdict(dict)
    theme = {}
    for i in ids:
        case = index["cases"][i]
        key = (case["suite"], case["case"], case["n"])
        by_case[key][case["variant"]] = i
        if case["suite"] == "theme":
            theme.setdefault(case["n"], {})[case["case"]] = i
    for (suite, case, n), base in by_case.items():
        tag = {"method": method, "pool": pool, "suite": suite, "case": case, "n": n}
        if suite == "tree":

            def path_vectors(label):
                return singles[index["cases"][base[label]]["ids"]]

            center = path_vectors("base").mean(axis=0)
            trees.append(tree_metrics(tag, vectors, center, base, native, tol))
            for variant in ("pair", "rotate"):
                actual = path_vectors("base")
                foil = path_vectors(variant)
                k = 2 if variant == "pair" else n
                source = vectors[base["base"]]
                changed = vectors[base[variant]]
                # Each parent is tested against its original and exchanged filename.
                diff = unit(actual[:k]) - unit(foil[:k])
                first = diff @ unit(source)
                other = -diff @ unit(changed)
                membership.append(
                    {
                        **tag,
                        "edit": variant,
                        "file_pairs": k,
                        "wins_original": int(np.sum(first > eps)),
                        "wins_swapped": int(np.sum(other > eps)),
                        "both": int(np.sum(np.minimum(first, other) > eps)),
                        "positive_contrast": int(np.sum((first + other) / 2 > eps)),
                        "mean_margin": float((first + other).mean() / 2),
                    }
                )
        if suite in ("binding", "roles"):
            bindings.append({**tag, **summary_pair(*(vectors[base[k]] for k in "ABPQ"), eps)})
    for n, groups in theme.items():
        vs = unit(np.stack([vectors[groups[t[0]]] for t in index["topics"]]))
        matrix = vs @ unit(labels).T
        for scoring, values in (("raw", matrix), ("centered", centered_retrieval(matrix))):
            for direction, rank in (("set_to_text", values), ("text_to_set", values.T)):
                themes.append(
                    {
                        "method": method,
                        "pool": pool,
                        "n": n,
                        "queries": len(vs),
                        "direction": direction,
                        "scoring": scoring,
                        **retrieval_metrics(rank, eps),
                    }
                )
    return trees, bindings, themes, membership
