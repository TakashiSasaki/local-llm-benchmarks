"""Measure regrouping, sequence order, and reference-vector geometry on the same inputs."""
import argparse
from collections import Counter
import itertools
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from local_llm_benchmarks.study import load, resolve_run, save


def unit(vectors):
    vectors = np.asarray(vectors, dtype=np.float64)
    norm = np.linalg.norm(vectors, axis=-1, keepdims=True)
    if np.any(norm == 0) or not np.all(np.isfinite(norm)):
        raise ValueError("Invalid embedding")
    return vectors / norm


def input_grid(design):
    families = [[f"{color} {animal}" for color, animal in zip(design["colors"], matching, strict=True)]
                for matching in itertools.permutations(design["animals"])]
    if families[0] != design["reference"]:
        raise ValueError("First matching must be the reference")
    return [list(itertools.permutations(family)) for family in families + design["ordered_sentences"]]


def audit_tokens(encoder, grid, names, design):
    tokenizer = encoder.tokenizer
    pieces = dict(zip(names, tokenizer(names, add_special_tokens=False)["input_ids"], strict=True))
    fingerprints = set()
    for family in grid[:-2]:
        for order in family:
            if any(len(pieces[phrase]) != 2 for phrase in order):
                raise ValueError("The six-slot experiment requires one token per color and animal")
            fingerprints.add(tuple(sorted((pos, token) for phrase in order
                                          for pos, token in enumerate(pieces[phrase], start=1))))
    if len(fingerprints) != 1:
        raise ValueError("The positions-only control leaked a grouping through tokenization")
    original, reversed_roles = design["ordered_sentences"]
    if Counter(pieces[original[0]]) != Counter(pieces[reversed_roles[0]]):
        raise ValueError("The inner-order probe changed its token inventory")
    return {
        "phrase_token_ids": pieces, "phrase_tokens": {s: tokenizer.convert_ids_to_tokens(ids) for s, ids in pieces.items()},
        "reset_content_position_token_multiset": sorted(fingerprints.pop()),
        "bos": tokenizer.bos_token_id, "eos": tokenizer.eos_token_id,
        "controlled_serial_positions": [0, 1, 2, 3, 4, 5, 6, 7],
        "controlled_local_positions": [0, 1, 2, 1, 2, 1, 2, 3],
        "native_comma_tokens": tokenizer.tokenize(", ".join(design["reference"])),
        "native_space_tokens": tokenizer.tokenize(" ".join(design["reference"])),
    }


def collect_geometry(encoder, run, config, design):
    grid = input_grid(design)
    names = list(dict.fromkeys(phrase for family in grid for phrase in family[0]))
    save(run / "configs/token-audit.json", audit_tokens(encoder, grid, names, design))
    save(run / "raw/inputs.json", {"orders": grid, "singleton_names": names})
    singles = np.stack([encoder.text(phrase, {}).vector.numpy() for phrase in names])
    vectors = {"singletons": singles}
    for method in [*config["methods"], "space_text"]:
        def encode(order):
            if method == "space_text":
                return encoder.text(" ".join(order), {}).vector.numpy()
            return encoder.encode(order, method).vector.numpy()
        vectors[method] = np.array([[encode(order) for order in family] for family in grid])
        print(f"Collected {method}", flush=True)
    np.savez_compressed(run / "raw/vectors.npz", **vectors)


def centroid_grid(singles, names, grid):
    lookup = dict(zip(names, singles.astype(np.float64), strict=True))
    # Arithmetic mean of ordinary unit sentence embeddings. Keep its original norm.
    return np.array([[np.mean([lookup[s] for s in order], axis=0) for order in family] for family in grid])


def compare(a, b):
    return {"l2": float(np.linalg.norm(a - b)), "cos": float(np.clip(unit(a) @ unit(b), -1, 1))}


def bounds(values):
    return {"min": float(np.min(values)), "median": float(np.median(values)), "max": float(np.max(values))}


def dispersion(vectors):
    n_families, n_orders, _ = vectors.shape
    within = [np.linalg.norm(group[i] - group[j]) for group in vectors
              for i, j in itertools.combinations(range(n_orders), 2)]
    between = [np.linalg.norm(vectors[i, :, None] - vectors[j, None, :], axis=-1)
               for i, j in itertools.combinations(range(n_families), 2)]
    return {"order_l2": bounds(within), "regroup_l2": bounds(between)}


def reference_geometry(vector, references, raw_center):
    result = {"centroid": compare(vector, raw_center), "unit_centroid": compare(vector, unit(raw_center))}
    for name, sequence in references.items():
        result[name] = {
            "reference_order": compare(vector, sequence[0]),
            "cos_over_orders": bounds(unit(sequence) @ unit(vector)),
            "l2_over_orders": bounds(np.linalg.norm(sequence - vector, axis=-1)),
            "normalized_mean_of_orders": compare(vector, unit(sequence.mean(axis=0))),
        }
    return result


def family_alignment(a, b, swapped):
    # Average out the outer ordering first, then compare all 15 regrouping distances.
    x, y = unit(a.mean(axis=1)), unit(b.mean(axis=1))
    pairs = np.triu_indices(len(x), k=1)
    dx = np.linalg.norm(x[:, None] - x[None, :], axis=-1)[pairs]
    dy = np.linalg.norm(y[:, None] - y[None, :], axis=-1)[pairs]
    similarities = x @ y.T
    return {"distance_pearson_15_pairs": float(np.corrcoef(dx, dy)[0, 1]),
            "reference_swap_direction_cos": compare(x[0] - x[swapped], y[0] - y[swapped])["cos"],
            "nearest_correct_of_six": int(np.sum(similarities.argmax(axis=1) == np.arange(len(x)))),
            "matched_cos_over_families": bounds(similarities.diagonal())}


def score_geometry(run, config, design):
    grid = input_grid(design)
    index = load(run / "raw/inputs.json")
    if index["orders"] != [[list(order) for order in family] for family in grid]:
        raise ValueError("Raw vectors and input order disagree")
    n = len(grid) - 2
    swap = tuple(design["regrouped_as_given"])
    family_id, order_id = next((i, family.index(swap)) for i, family in enumerate(grid[:n]) if swap in family)
    reverse_id = grid[0].index(tuple(reversed(design["reference"])))
    with np.load(run / "raw/vectors.npz", allow_pickle=False) as raw:
        raw_center = centroid_grid(raw["singletons"], index["singleton_names"], grid)
        arrays = {k: raw[k].astype(np.float64) for k in [*config["methods"], "space_text"]}
    arrays["unit_centroid"] = unit(raw_center)
    for key, a in arrays.items():
        if a.shape != (len(grid), len(grid[0]), 768) or not np.allclose(np.linalg.norm(a, axis=-1), 1, atol=1e-6, rtol=0):
            raise ValueError(f"Unexpected vector shape or normalization in {key}")
    results = {}
    for method, a in arrays.items():
        metrics = dispersion(a[:n])
        metrics.update(
            reverse_example=compare(a[0, 0], a[0, reverse_id]),
            regrouped_as_given=compare(a[0, 0], a[family_id, order_id]),
            regrouped_canonical=compare(a[0, 0], a[family_id, 0]),
            inner_order_same_inventory=compare(a[-2, 0], a[-1, 0]),
            inner_probe_outer_max_l2=dispersion(a[-2:])["order_l2"]["max"],
        )
        results[method] = metrics
    references = {k: arrays[k][0] for k in ("family_serial", "text", "space_text")}
    geometry = {k: reference_geometry(arrays[k][0, 0], references, raw_center[0, 0])
                for k in ("family_mask", "focused", "text")}
    align = {k: {ref: family_alignment(arrays[k][:n], arrays[ref][:n], family_id)
                 for ref in ("family_serial", "text", "unit_centroid")} for k in ("family_mask", "focused")}
    threshold = config["l2_tolerance"]
    control = results["family_positions"]
    collapsed = max(control["order_l2"]["max"], control["regroup_l2"]["max"]) < threshold
    def distinguishes(k):
        m = results[k]
        return (max(m["order_l2"]["max"], m["inner_probe_outer_max_l2"]) < threshold
                and min(m["regroup_l2"]["min"], m["inner_order_same_inventory"]["l2"]) > threshold)
    passed = collapsed and all(distinguishes(k) for k in ("family_mask", "focused"))
    return {"outcome": "passed" if passed else "partial",
            "headline": f"{n} matchings x {len(grid[0])} orders; positions-only collapse {collapsed}; "
                        f"family mask separates {distinguishes('family_mask')}; focused separates {distinguishes('focused')}",
            "methods": results, "reference_centroid_norm": float(np.linalg.norm(raw_center[0, 0])),
            "reference_geometry": geometry, "cross_family_alignment": align,
            "example_matching_and_order_zero_based": [family_id, order_id]}


def plot_distances(run, output):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LogNorm

    methods = [("text", "Comma-separated text"), ("family_positions", "Local positions only"),
               ("family_mask", "Local positions + member mask"), ("focused", "Each member as focus")]
    orders = load(run / "raw/inputs.json")["orders"][:-2]
    count, stride = len(orders), len(orders[0])
    fig, axes = plt.subplots(1, 4, figsize=(12.5, 3.6), layout="constrained")
    with np.load(run / "raw/vectors.npz", allow_pickle=False) as raw:
        for ax, (key, title) in zip(axes, methods, strict=True):
            v = raw[key][:count].reshape(count * stride, -1).astype(np.float64)
            d = np.linalg.norm(v[:, None] - v[None, :], axis=-1)
            img = ax.imshow(np.maximum(d, 1e-6), norm=LogNorm(1e-6, 1), cmap="viridis",
                            interpolation="nearest")
            centers = np.arange(count) * stride + (stride - 1) / 2
            ax.set_xticks(centers, range(1, count + 1))
            ax.set_yticks(centers, range(1, count + 1))
            for edge in np.arange(1, count) * stride - 0.5:
                ax.axhline(edge, color="white", lw=0.4, alpha=0.62)
                ax.axvline(edge, color="white", lw=0.4, alpha=0.62)
            ax.set_title(title, fontsize=10)
            ax.set_xlabel("Color–animal matching")
    axes[0].set_ylabel("Color–animal matching")
    bar = fig.colorbar(img, ax=axes, shrink=0.83, ticks=[1e-6, 1e-4, 1e-2, 1])
    bar.set_ticklabels(["≤10⁻⁶", "10⁻⁴", "10⁻²", "1"])
    bar.set_label("L2 distance")
    fig.savefig(output, dpi=155, facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Plot pairwise distances from collected family vectors")
    p.add_argument("--run", required=True)
    p.add_argument("--plot", required=True, type=Path)
    args = p.parse_args()
    plot_distances(resolve_run(args.run), args.plot)
