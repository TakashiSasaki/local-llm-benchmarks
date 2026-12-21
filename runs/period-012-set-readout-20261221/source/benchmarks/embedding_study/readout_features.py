"""Two fixed queries and a file-keyed readout from already collected model outputs."""

from collections import defaultdict
import numpy as np

from joint_cases import contextual_votes, delta_code, paths_from
from one_pass_analysis import read_chunks
from path_analysis import verify_archive
from path_metrics import read, unit
from relation_embedding import AssociationEncoder, prefix_sign, projections


def key_vector(paths, stems, seed):
    """The caller supplies one contextual vector per distinct exact path."""
    if len(set(paths)) != len(paths) or len(paths) != len(stems):
        raise ValueError("Paths and stems must be aligned after deduplication")
    signs = np.stack([prefix_sign(("file", *p), seed, stems.shape[1]) for p in paths])
    return unit((signs * unit(stems)).sum(axis=0))


def directions(word, refs, colors, seed):
    """No set labels, cue names, target representation or test vectors are inputs."""
    red, blue = unit(colors)
    sense = refs[0] - refs[1]
    d = len(sense)
    u, v = projections(seed, d)
    contrast = unit(prefix_sign(("data",), seed, d) * ((red - blue) @ u) * (sense @ v))
    key = prefix_sign(("file", "data", "red", word + ".txt"), seed, d) * unit(sense)
    return {
        "path_mean": unit(sense),
        "association": contrast,
        "context_association": contrast,
        "keyed": key,
        "combined_keyed": np.concatenate([np.zeros(d), key]),
    }


def derived(rows, stems, lookup, association, seed):
    keyed = key_vector(rows, stems, seed)
    return {
        "context_association": contextual_votes(AssociationEncoder(lookup, seed), rows, stems),
        "keyed": keyed,
        "combined_keyed": unit(np.concatenate([association, keyed])),
    }


def extract(source, cfg):
    index = read(source / "raw/inputs.json")
    journal = read(source / "configs/blocks.json")
    verify_archive(source, journal)
    records = index["records"]
    words = list(index["words"])
    with np.load(source / "raw/references.npz", allow_pickle=False) as data:
        refs = {w: unit(unit(data["ref_" + w]).mean(axis=1)) for w in words}
    seeds = cfg["seeds"]

    def name(method, seed):
        return f"{method}_{seed}"

    # Do not load the source archive's target-state matrix.
    with np.load(source / "summaries/vectors.npz", allow_pickle=False) as data:
        existing = {
            name(m, s): data[name(m, s)]
            for m in ("path_mean", "association", "context_association")
            for s in seeds
            if m != "path_mean" or s == seeds[0]
        }
    query, full, neutral = defaultdict(list), defaultdict(list), defaultdict(list)
    for ids, data in read_chunks(source, journal, "joint", len(records)):
        vectors = delta_code([t for i in ids for t in records[i]["texts"]], data["vectors"], True)
        keys = [p for i in ids for p in dict.fromkeys(records[i]["ids"])]
        stems = delta_code(keys, data["stems"], True).reshape(len(ids), 100, 768)
        start = 0
        for k, i in enumerate(ids):
            r = records[i]
            rows = list(dict.fromkeys(paths_from(index, r)))
            ix, word = r["target"], r["word"]
            if rows[ix] != ("data", "red", word + ".txt") or len(rows) != 100:
                raise ValueError("Unexpected target or path count")
            names = [index["texts"][j] for j in r["texts"]]
            lookup = dict(zip(names, vectors[start : start + len(names)], strict=True))
            start += len(names)
            if i == 0:
                colors = [lookup["red"], lookup["blue"]]
                for s in seeds:
                    for w in words:
                        for method, v in directions(w, refs[w], colors, s).items():
                            if method != "path_mean" or s == seeds[0]:
                                query[name(method, s)].append(v)
            replaced = stems[k].copy()
            replaced[ix] = lookup[word]
            for s in seeds:
                assoc = existing[name("association", s)][i]
                if s == seeds[0]:
                    full[name("path_mean", s)].append(existing[name("path_mean", s)][i])
                full[name("association", s)].append(assoc)
                for output, values in ((full, stems[k]), (neutral, replaced)):
                    for method, v in derived(rows, values, lookup, assoc, s).items():
                        output[name(method, s)].append(v)
    mat = {k: np.stack(v) for k, v in full.items()}
    if set(mat) != set(query) or any(
        not np.allclose(mat[k], a, rtol=0, atol=1e-12) for k, a in existing.items()
    ):
        raise ValueError("Replay differs from original set vectors")
    fields = ("split", "pair", "word", "form", "side", "binding", "order")
    meta = {"words": words, "records": [{k: r[k] for k in fields} for r in records]}
    return meta, {
        "vectors": mat,
        "reset": {k: np.stack(v) for k, v in neutral.items()},
        "queries": {k: np.stack(v) for k, v in query.items()},
    }
