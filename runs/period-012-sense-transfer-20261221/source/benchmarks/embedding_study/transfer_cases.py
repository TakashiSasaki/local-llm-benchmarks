"""Prespecified direct transfer of sibling-only schedules to disjoint target nouns."""

from collections import Counter
from path_metrics import read
from sibling_cases import opening, paths


def generate(root, cfg):
    folder = root / "datasets/path-sets"
    words = read(root / cfg["dataset"] / "senses.json")["words"]
    old = read(folder / "v1/senses.json")["words"]
    colors = read(folder / "v1/topics.json")["colors"]
    if len(words) != 24 or set(words).intersection(old):
        raise ValueError("Targets must be new")
    names, samples, blocks = {}, [], {}
    for word, sides in words.items():
        for _, cues, refs in sides:
            if len(refs) != 3 or any(not s.startswith(word + " ") for s in refs) or len(cues) != 4:
                raise ValueError("Incomplete transfer example")
        clues = [v[1] for v in sides]
        if len(sides) != 2 or len(set([word, "sample", *clues[0], *clues[1]])) != 10:
            raise ValueError("Distinct target and cue names required")
        for side in (0, 1):
            rows = ["/data/red/" + s + ".txt" for s in [word, *clues[side]]]
            rows += ["/data/blue/" + s + ".txt" for s in ["sample", *clues[1 - side]]]
            rows += [f"/other/{colors[i % 10]}/note{i}.txt" for i in range(90)]
            ids = [names.setdefault(s, len(names)) for s in rows]
            samples.append({"word": word, "form": "new", "side": side, "n": 100, "ids": ids})
    for method in cfg["methods"]:
        edge, m = opening(method)
        for i in range(0, len(samples), 12):
            blocks[f"{method}-{i:03}"] = {
                "method": method,
                "edge": edge,
                "m": m,
                "n": 100,
                "trace": True,
                "ids": list(range(i, i + 12)),
            }
    index = {"strings": list(names), "samples": samples, "blocks": blocks, "words": words}
    for a, b in zip(samples[::2], samples[1::2], strict=True):
        p, q = [paths(index, r) for r in (a, b)]
        if (
            p[0] != q[0]
            or len(set(p)) != 100
            or len(set(q)) != 100
            or Counter(x for r in p for x in r) != Counter(x for r in q for x in r)
        ):
            raise ValueError("Failed fixed-vocabulary swap")
    if len(samples) != 48 or len(blocks) != 40 or len(set(cfg["methods"])) != 10:
        raise ValueError("Unexpected transfer coverage")
    return index
