"""Controlled counterexamples for unordered sets of three-field sequences."""

from importlib.util import find_spec
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks/embedding_study"))


@unittest.skipUnless(find_spec("numpy"), "Requires numpy")
class Triples(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from triple_cases import build

        cls.index = build(ROOT, 12021)

    def test_word_pairs_are_not_enough(self):
        from triple_cases import projections

        index = self.index
        self.assertEqual(len(index["records"]), 368)
        for c in index["comparisons"]:
            for a, b in (c["ids"][:2], c["ids"][2:]):
                x, y = [list(map(tuple, index["records"][i]["rows"])) for i in (a, b)]
                self.assertEqual(projections(x), projections(y))
                self.assertNotEqual(set(x), set(y))
                self.assertIn(len(set(x)), (4, 100))

    def test_third_order_and_exact_kernel(self):
        import numpy as np
        from triple_features import centered, explicit, inner, encode, inputs

        rng = np.random.default_rng(100)
        table = {s: rng.normal(size=7) for s in self.index["texts"]}
        records = self.index["records"]

        def features(rows):
            values = inputs(rows, table)
            raw = centered(*values[1:])
            outputs, norm = encode(*values, 12021)
            return outputs, raw

        a, b, g, r = [features(records[i]["rows"]) for i in (0, 1, 8, 4)]
        np.testing.assert_allclose(a[0]["pairs"], b[0]["pairs"], atol=1e-13)
        np.testing.assert_allclose(a[0]["triple"], -b[0]["triple"], atol=1e-13)
        np.testing.assert_allclose(a[0]["triple"], g[0]["triple"], atol=1e-13)
        np.testing.assert_allclose(a[0]["combined"], r[0]["combined"], atol=1e-13)
        for u in (a, b, g, r):
            for v in (a, b, g, r):
                self.assertAlmostEqual(
                    inner(u[1], v[1]), float((explicit(u[1]) * explicit(v[1])).sum()), places=14
                )

    def test_replay_scope_and_dimensions(self):
        from triple_features import inputs
        from triple_analysis import results
        import numpy as np

        rng = np.random.default_rng(2121)
        samples = {k: rng.normal(size=10) for k in self.index["texts"]}
        parts = [inputs(r["rows"], samples) for r in self.index["records"]]
        cfg = {"seeds": [12021, 12022, 12023], "margin": 1e-5, "numerical_tolerance": 1e-4}
        summary, tables, vectors = results(self.index, cfg, parts, [{"tokens": 10} for _ in parts])
        self.assertTrue(summary["controls_pass"])
        self.assertEqual(len(tables["scores"]), 97 * 11)
        self.assertEqual(len(tables["search"]), 22)
        self.assertEqual(vectors["combined_12021"].shape, (368, 20))
        controls = [r for r in tables["scores"] if r["method"] == "pairs"]
        self.assertFalse(any(r["directions"] for r in controls))
