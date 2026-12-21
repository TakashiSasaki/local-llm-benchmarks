"""Packed comparison and parent-only generalization fixtures, independent of torch."""

import random

from path_cases import build_index, clean
from relation_cases import specifications, texts, audit_grams


def make_index(root, cfg):
    rng = random.Random(cfg["seed"])
    records = []
    inventory = {}
    paths = {}

    def add(meta, label, ordered):
        unique = clean(ordered)
        ids = [inventory.setdefault(x, len(inventory)) for x in texts(unique)]
        records.append(
            {
                **meta,
                "variant": label,
                "paths": [paths.setdefault(p, len(paths)) for p in ordered],
                "text_ids": ids,
            }
        )

    for meta, variants in specifications(root):
        if meta["depth"] != cfg["bridge_depth"]:
            continue
        audit_grams(variants, meta["depth"])
        for label, value in variants.items():
            add(meta, label, value)
        if meta["pair"] == 0:
            base = variants["A"]
            for label, value in (
                ("reverse", base[::-1]),
                ("shuffle", rng.sample(base, len(base))),
                ("duplicate", base + [base[0]]),
            ):
                add(meta, label, value)
    # Hold the target file and every sibling fixed. Only the opposite branch changes.
    cases = build_index(root / "datasets/path-sets/v1", cfg)
    probes = []

    def probe(name, side, n, variant, rows):
        target = ("data", "red", name + ".txt")
        probes.append(
            {
                "word": name,
                "side": side,
                "n": n,
                "variant": variant,
                "target": rows.index(target),
                "paths": [paths.setdefault(p, len(paths)) for p in rows],
            }
        )

    for case in cases["cases"]:
        if case["suite"] != "crossed":
            continue
        name = case["case"]
        side = int(case["variant"])
        n = case["n"]
        rows = [tuple(cases["elements"][i]["parts"]) for i in case["ids"]]
        probe(name, side, n, "base", rows)
        if n == 100:
            probe(name, side, n, "reverse", rows[::-1])
            probe(name, side, n, "shuffle", rng.sample(rows, len(rows)))
            replacement = [("data", "blue", f"control{i}.txt") for i in range(4)]
            probe(name, side, n, "blue_only", rows[:6] + replacement + rows[10:])
    if len(records) != 459 or len(probes) != 120:
        raise ValueError("Fixture coverage changed")
    return {
        "records": records,
        "probes": probes,
        "texts": list(inventory),
        "paths": [list(p) for p in paths],
        "words": cases["words"],
    }


def resolve_paths(index, record):
    return [tuple(index["paths"][p]) for p in record["paths"]]
