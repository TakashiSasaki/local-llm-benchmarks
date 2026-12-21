"""Sweep all opening depths in a single folder and check equivalent 100-path cases."""

from path_analysis import standard_schedules
from path_metrics import read


def opening(method):
    if method == "closed":
        return "lower", 0
    if method == "open":
        return "lower", 24
    edge, m = method.split("-")
    return edge, int(m)


def generate(root, cfg):
    base = root / "datasets/path-sets"
    original = read(base / "v1/senses.json")["words"]
    other = read(base / "joint-v1/clues.json")["words"]
    colors = read(base / "v1/topics.json")["colors"]
    blocks = {}
    samples = []
    names = {}
    strings = []
    controls = cfg["baseline_stems"]
    for size in (5, 100):
        if size == 100:
            witnesses = cfg["witnesses"]
        else:
            witnesses = list(original)
        start = len(samples)
        for w in witnesses:
            sources = {"original": [x[1] for x in original[w]], "alias": other[w]}
            if size == 5:
                sources["baseline"] = controls
            for form, clues in sources.items():
                for side, group in enumerate(clues):
                    red = ["/data/red/" + s + ".txt" for s in [w, *group]]
                    rows = red
                    if size == 100:
                        rows = red + ["/data/blue/" + s + ".txt" for s in ["sample", *clues[1 - side]]]
                        rows.extend(f"/other/{colors[i % 10]}/note{i}.txt" for i in range(90))
                    if len(set(rows)) != size or len(rows) != size:
                        raise ValueError("Nonunique sibling probe")
                    ids = [names.setdefault(t, len(names)) for t in rows]
                    samples.append({"word": w, "form": form, "side": side, "n": size, "ids": ids})
        for method in standard_schedules():
            edge, m = opening(method)
            if size == 100 and m not in (6, 12, 18):
                continue
            blocks[f"{size:03}-{method}"] = {
                "method": method,
                "edge": edge,
                "m": m,
                "n": size,
                "trace": m in cfg["save_layers"],
                "ids": list(range(start, len(samples))),
            }
    if len(samples) != 84 or len(blocks) != 54 or sum(len(b["ids"]) for b in blocks.values()) != 3528:
        raise ValueError("Missing sibling probes")
    strings.extend(names)
    return {"strings": strings, "samples": samples, "blocks": blocks, "words": original}


def paths(index, sample):
    return [tuple(index["strings"][i][1:].split("/")) for i in sample["ids"]]
