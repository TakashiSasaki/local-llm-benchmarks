"""Three-slot sequence sets with identical histograms for every pair of slots."""

from collections import Counter
from itertools import combinations, product
import random

from path_cases import clean, render
from path_metrics import read

SLOTS = tuple(combinations(range(3), 2))


def projections(rows):
    return [Counter((row[i], row[j]) for row in rows) for i, j in SLOTS]


def parity(fields, form, flip):
    if len(fields) != 3 or any(len(f) != 4 for f in fields):
        raise ValueError("Expected three binary fields and their aliases")
    return [
        tuple(f[2 * form + bit] for f, bit in zip(fields, (x, y, x ^ y ^ flip), strict=True))
        for x, y in product(range(2), repeat=2)
    ]


def row_texts(rows):
    phrases = [render(row, "words") for row in rows]
    if len(set(phrases)) != len(rows) or any(len(row) != 3 for row in rows):
        raise ValueError("Expected distinct three-field phrases")
    return list(dict.fromkeys(phrases + [s for row in rows for s in row]))


def build(root, seed):
    data = read(root / "datasets/path-sets/triples-v1/aliases.json")
    sets = [(lang, i, t) for lang in ("english", "japanese") for i, t in enumerate(data[lang])]
    rng = random.Random(seed)
    records, texts, comparisons, controls = [], {}, [], []

    def add(rows):
        unique = clean(rows)
        if len(unique) not in (4, 100):
            raise ValueError("Unintended collision")
        names = [texts.setdefault(t, len(texts)) for t in row_texts(unique)]
        records.append({"rows": [list(r) for r in rows], "texts": names})
        return len(records) - 1

    def contrast(layout, i, four):
        for a, b in (four[:2], four[2:]):
            x, y = [list(map(tuple, records[j]["rows"])) for j in (a, b)]
            if set(x) == set(y) or projections(x) != projections(y):
                raise ValueError("Inconsistent equal-pair contrast")
        lang, k = sets[i][:2] if i >= 0 else ("all", -1)
        comparisons.append({"layout": layout, "language": lang, "example": k, "ids": four})
        if i in (0, 12) or i == -1:
            a = four[0]
            if any(c["base"] == a for c in controls):
                return
            rows = records[a]["rows"]
            for name, alt in (
                ("reverse", rows[::-1]),
                ("shuffle", rng.sample(rows, len(rows))),
                ("duplicate", rows + [rows[0]]),
                ("inside", [(y, x, z) for x, y, z in rows]),
            ):
                controls.append({"layout": layout, "name": name, "base": a, "altered": add(alt)})

    for i, (_, _, fields) in enumerate(sets):
        for layout in ("only", "grid", "one_change"):
            four = []
            for form, flip in product(range(2), repeat=2):
                rows = parity(fields, form, flip)
                if layout != "only":
                    xs = fields[0][2 * form : 2 * form + 2]
                    rows += list(
                        product(
                            xs,
                            ["plain", "smooth", "soft", "hard", "light", "heavy"],
                            [
                                "tile",
                                "bottle",
                                "folder",
                                "handle",
                                "plate",
                                "panel",
                                "basket",
                                "button",
                            ],
                        )
                    )
                    if layout == "one_change":
                        rows[-1] = (rows[-1][0], "rough", rows[-1][2])
                four.append(add(rows))
            contrast(layout, i, four)

    def mixed(form, changed):
        merged = []
        for i, (_, _, t) in enumerate(sets):
            merged.extend(parity(t, form, int(i in changed)))
        merged.extend([("fixed", "record", str(k)) for k in range(4)])
        return add(merged)

    search = [[mixed(f, set()), *(mixed(f, {i}) for i in range(len(sets)))] for f in range(2)]
    for i in range(len(sets)):
        contrast("mixed", i, [j for group in search for j in (group[0], group[i + 1])])
    contrast(
        "all_flipped",
        -1,
        [j for f in range(2) for j in (search[f][0], mixed(f, set(range(len(sets)))))],
    )
    if len(records) != 368 or len(comparisons) != 97 or len(controls) != 28:
        raise ValueError("Unexpected triple coverage")
    return {
        "records": records,
        "texts": list(texts),
        "comparisons": comparisons,
        "controls": controls,
        "search": search,
    }
