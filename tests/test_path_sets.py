"""Regression tests for path-set geometry, mask layouts and long-range controls."""

from importlib.util import find_spec
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [
    str(ROOT / "benchmarks/embedding_study"),
    str(ROOT / "integrations/embedding-mcp/scripts"),
]
from path_cases import build_index, clean, inventory, render
from folder_request import embed_request, inspect_request, check_reply


class InputTests(unittest.TestCase):
    def test_order_inside_and_duplicate_outside(self):
        a = ["a", "b"]
        b = ["b", "a"]
        self.assertEqual(clean([a, b, a]), [tuple(a), tuple(b)])
        self.assertEqual(render(a), "/a/b")
        self.assertEqual(render(b, "words"), "b a")
        for invalid in (["a/b"], [".."], [""], []):
            with self.assertRaises(ValueError):
                render(invalid)
        with self.assertRaises(ValueError):
            clean(["ab", "cd"])

    def test_known_panel_and_balanced_cues(self):
        x = build_index(ROOT / "datasets/path-sets/v1", {"sizes": [4, 10, 25, 50, 100], "seed": 12021})
        self.assertEqual(len(x["cases"]), 608)
        self.assertEqual(sum(r["panel"] for r in x["cases"]), 41)
        self.assertEqual(len(x["elements"]), 1923)
        groups = {}
        for row in x["cases"]:
            if row["suite"] != "crossed":
                continue
            ids = row["ids"]
            paths = [x["elements"][j]["parts"] for j in ids]
            key = row["case"], row["n"]
            self.assertEqual(paths[0][-1], row["case"] + ".txt")
            self.assertEqual(len(set(ids)), row["n"])
            self.assertEqual(groups.setdefault(key, inventory(paths)), inventory(paths))
        self.assertEqual(len(groups), 24)

    def test_parent_layout_fails_closed(self):
        paths = ["/b/sub/q", "/a/sub/q", "/b/sub/q"]
        self.assertEqual(inspect_request(paths)["input"], "/a/sub/q<eos><bos>/b/sub/q")
        layout = {"token_ids": [2, 7, 1, 2, 8, 1], "layout_id": "x", "token_count": 6}
        q, lengths = embed_request(paths, layout)
        self.assertEqual(lengths, [3, 3])
        self.assertEqual(q["position_ids"], [0, 1, 2, 0, 1, 2])
        rules = [
            dict(index=i, key=t["key"], query=t["query"]) for i, t in enumerate(q["mask"]["rules"])
        ]
        self.assertEqual(len(rules), 2)
        r = {**layout, "position_ids": q["position_ids"], "resolved_spans": {"rules": rules}}
        check_reply(q, r)
        r["resolved_spans"]["rules"] = rules[:1]
        with self.assertRaises(ValueError):
            check_reply(q, r)
        for bad in ([], ["/a/<eos>"], ["/a//name"], [f"/{i}/name" for i in range(34)]):
            with self.assertRaises(ValueError):
                inspect_request(bad)
        with self.assertRaises(ValueError):
            embed_request(paths, {**layout, "token_ids": [2, 7, 1, 9, 8, 1]})
        with self.assertRaises(ValueError):
            embed_request(["/z"], {**layout, "token_ids": [2] + [7] * 511 + [1], "token_count": 513})


@unittest.skipUnless(find_spec("numpy"), "requires NumPy")
class GeometryTests(unittest.TestCase):
    def test_short_subsequences_and_distinguishing_span(self):
        from relation_cases import specifications, audit_grams, inventory as terms

        count = 0
        for tag, variants in specifications(ROOT):
            audit_grams(variants, tag["depth"])
            count += 1
        self.assertEqual(count, 432)
        self.assertEqual(len(terms(ROOT)), 1747)

    def test_binding_invariance_and_no_signal(self):
        from relation_embedding import AssociationEncoder
        from relation_cases import texts, stem
        from joint_cases import contextual_votes
        import numpy as np

        first = [("root", "white", "bridge", "dog.txt"), ("root", "black", "bridge", "cat.txt")]
        other = [("root", "white", "bridge", "cat.txt"), ("root", "black", "bridge", "dog.txt")]
        rng = np.random.default_rng(4)
        raw = {k: rng.standard_normal(12) for k in texts(first + other)}
        encoder = AssociationEncoder(raw, 12021)
        a = encoder.encode(first)
        b = encoder.encode(other)
        repeated = encoder.encode(first[::-1] + first)
        for k in a:
            np.testing.assert_allclose(a[k], repeated[k], atol=1e-12)
        for k in ("components", "adjacent"):
            np.testing.assert_allclose(a[k], b[k], atol=1e-12)
        np.testing.assert_allclose(a["association"], -b["association"], atol=1e-12)
        leaf = [raw[stem(row[-1])] for row in first]
        np.testing.assert_allclose(a["association"], contextual_votes(encoder, first, leaf), atol=1e-12)
        one = encoder.encode(first[:1])
        self.assertAlmostEqual(np.linalg.norm(one["combined"]), 1.0)
        self.assertEqual(np.linalg.norm(one["association"]), 0)

    def test_distances_are_not_classification_and_ties_do_not_win(self):
        from path_metrics import summary_pair, retrieval_metrics, unit
        import numpy as np

        r = summary_pair([1, 0], [2, 1], [1, 0], [0, 1], 1e-5)
        self.assertGreater(r["source_l2"], 0.0)
        self.assertEqual(r["directions"], 1)
        self.assertEqual(r["both"], 0)
        z = retrieval_metrics(np.ones((4, 4)), 1e-5)
        self.assertEqual(z["strict_top1"], 0)
        self.assertAlmostEqual(z["mrr"], 0.25)
        with self.assertRaises(ValueError):
            unit([0, 0])

    def test_codebook_probes_and_disjoint_calibration(self):
        from many_bindings import codes_for, fixtures
        from unknown_query import independent_codes
        import numpy as np

        k, sides = fixtures(ROOT, "new")
        self.assertEqual(k, 24)
        self.assertEqual(len(sides[0][0]), 100)
        codes, controls = codes_for(k, {"seed": 12021, "candidates": 256})
        self.assertEqual(len(np.unique(codes, axis=0)), 256)
        self.assertTrue((codes.sum(axis=0) == 128).all())
        for h, x in controls.items():
            self.assertTrue(((codes != x).sum(axis=1) == h).all())
        calibration = independent_codes(codes, 12021)
        self.assertEqual(len(np.unique(np.vstack([codes, *calibration]), axis=0)), 512)

    def test_tensor_shortcut_agrees_with_materialization(self):
        from many_bindings import fixtures, factors, materialize, exact_dot
        from unknown_query import explicit_tensor
        from relation_cases import texts
        import numpy as np

        k, sides = fixtures(ROOT, "new")
        rnd = np.random.default_rng(17)
        inputs = texts([p for side in sides for paths in side for p in paths])
        lookup = {word: rnd.normal(size=12) for word in inputs}
        m, n = (factors(lookup, s, k) for s in sides)
        x, y = rnd.integers(0, 2, size=(2, k))
        a, b = np.r_[1, x], np.r_[1, y]
        expected = explicit_tensor(lookup, materialize(sides[0], x)) @ explicit_tensor(
            lookup, materialize(sides[1], y)
        )
        got = (a @ exact_dot(m, n) @ b) / np.sqrt((a @ exact_dot(m, m) @ a) * (b @ exact_dot(n, n) @ b))
        self.assertAlmostEqual(got, expected, places=12)

    def test_roundtrip_storage_and_joint_targets(self):
        from joint_cases import delta_code, build_joint, paths_from
        from joint_analysis import score_four
        import numpy as np

        rng = np.random.default_rng(4)
        keys = [1, 2, 3, 2, 2, 3]
        v = rng.normal(size=(len(keys), 7)).astype(np.float32)
        np.testing.assert_array_equal(v, delta_code(keys, delta_code(keys, v), True))
        index = build_joint(ROOT, 12021)
        self.assertEqual(len(index["records"]), 204)
        for r in index["records"]:
            values = paths_from(index, r)
            self.assertEqual(len(set(values)), 100)
            self.assertEqual(values[r["target"]][-1], r["word"] + ".txt")
        correct = list(score_four(np.eye(4), {}, 1e-5))
        self.assertEqual(sum(r["four"] for r in correct), 8)
        flip = list(score_four(np.eye(4)[:, [1, 0, 3, 2]], {}, 1e-5))
        self.assertEqual(sum(r["binding_win"] for r in flip), 0)
        self.assertEqual(sum(r["four"] for r in flip), 0)


@unittest.skipUnless(find_spec("torch") and find_spec("transformers"), "requires the text environment")
class MaskTests(unittest.TestCase):
    def test_parent_is_full_prefix_and_components_remain_isolated(self):
        import torch
        from path_encoder import masks_for

        rows = [
            ("red", "shared", "a"),
            ("blue", "shared", "b"),
            ("red", "shared", "c"),
            (None, 0, None),
            (None, 1, None),
        ]
        pos, masks, opened = masks_for(rows, [3, 514, 3, 3, 3], "parent-06", 512)
        self.assertEqual(sum(opened), 6)
        full = masks[True]["full_attention"][0, 0]
        local = masks[True]["sliding_attention"][0, 0]
        self.assertTrue(torch.isneginf(full[0, 3]))
        self.assertEqual(pos[0, 517].item(), 0)
        self.assertEqual(local[0, 517].item(), 0.0)
        self.assertTrue(torch.isneginf(local[3, 516]))
        self.assertEqual(full[3, 516].item(), 0.0)
        self.assertTrue(torch.isneginf(full[520, 523]))
        self.assertTrue(torch.isneginf(full[520, 0]))
        self.assertTrue(torch.isneginf(masks[False]["full_attention"][0, 0, 0, 517]))

    def test_balanced_total_bias_and_hook_cleanup(self):
        import torch
        import math
        from path_encoder import masks_for
        from one_pass_study import count_call

        _, masks, opened = masks_for([("a",), ("b",), ("c",)], [2, 2, 2], "balanced-06", 512)
        self.assertEqual(sum(opened), 6)
        full = masks[True]["full_attention"][0, 0]
        self.assertAlmostEqual(full[0, 2].item(), -math.log(2))
        self.assertEqual(full[0, 1].item(), 0)
        model = torch.nn.Identity()
        with self.assertRaises(ValueError):
            with count_call(model):
                model(torch.ones(1))
                model(torch.ones(1))
        self.assertFalse(model._forward_pre_hooks)


@unittest.skipUnless(find_spec("numpy"), "Requires NumPy")
class SiblingControls(unittest.TestCase):
    def test_five_path_subset_and_matched_depths(self):
        from sibling_cases import generate, paths
        from path_metrics import read

        data = generate(ROOT, read(ROOT / "experiments/period-012/configs/sibling.json"))
        small = {}
        for r in data["samples"]:
            k = r["word"], r["form"], r["side"]
            rows = paths(data, r)
            self.assertEqual(len(set(rows)), r["n"])
            self.assertEqual(rows[0], ("data", "red", k[0] + ".txt"))
            self.assertEqual(small.setdefault(k, rows[:5]), rows[:5])
            self.assertEqual([x for x in rows if x[:-1] == ("data", "red")], rows[:5])
        self.assertEqual(len(small), 72)
        for n in (6, 12, 18):
            self.assertEqual(
                data["blocks"][f"100-upper-{n:02}"]["ids"], data["blocks"][f"100-lower-{n:02}"]["ids"]
            )

    def test_selection_uses_only_initial_cues(self):
        from sibling_analysis import contributions, choose

        rows = []
        for edge, m, base, alias in (
            ("upper", 6, 1, 1),
            ("lower", 6, 1, 0),
            ("lower", 12, 1, 1),
            ("lower", 1, 0, 1),
        ):
            for form, ok in (("original", base), ("alias", alias)):
                values = contributions(0.30, -0.10 if ok else 0.20, 0.0, 1e-5)
                self.assertTrue(values["shift"])
                self.assertEqual(values["both"], ok)
                rows.append(
                    dict(
                        method=f"{edge}-{m:02}",
                        edge=edge,
                        m=m,
                        word="one",
                        form=form,
                        offset="raw",
                        **values,
                    )
                )
        best = choose(rows)[2][0]
        self.assertEqual(best["method"], "lower-06")
        self.assertEqual(best["retained"], 0)
        self.assertEqual(contributions(0.30, 0.20, 0.25, 1e-5)["both"], 1)
        self.assertEqual(contributions(0.25, 0.20, 0.25, 1e-5)["both"], 0)


@unittest.skipUnless(find_spec("numpy"), "requires numpy")
class FixedQueryTests(unittest.TestCase):
    def test_keyed_order_and_fixed_query(self):
        import numpy as np
        from readout_features import directions, key_vector
        from readout_analysis import projections_only

        paths = [("data", "red", "bat.txt"), ("data", "blue", "ball.txt")]
        rows = np.eye(8)[:2]
        q = directions("bat", rows, rows, 1)
        v = key_vector(paths, rows, 1)
        np.testing.assert_allclose(key_vector(paths[::-1], rows[::-1], 1), v)
        with self.assertRaises(ValueError):
            key_vector(paths + paths[:1], np.vstack([rows, rows[0]]), 1)
        for name, x in q.items():
            self.assertAlmostEqual(np.linalg.norm(x), 1)
            np.testing.assert_allclose(directions("bat", rows[::-1], rows, 1)[name], -x)
        score = projections_only(v[None, :], q["keyed"][None, :], [0])
        self.assertAlmostEqual(score[0], v @ q["keyed"])
        self.assertTrue(np.all(q["combined_keyed"][:8] == 0))

    def test_adding_other_queries_does_not_change_a_score(self):
        import numpy as np
        from readout_analysis import projections_only

        vectors = np.array([[0.0, 1.0], [1.0, 0.0]])
        queries = np.eye(2)
        a = projections_only(vectors, queries, [1, 1])
        b = projections_only(vectors[:1], queries, [1])
        np.testing.assert_array_equal(a, [1.0, 0.0])
        self.assertEqual(a[0], b[0])
        with self.assertRaises(ValueError):
            projections_only(vectors, queries * 0, [1, 1])


@unittest.skipUnless(find_spec("numpy"), "requires numpy")
class SenseTransferTests(unittest.TestCase):
    def test_disjoint_and_fixed_inventory(self):
        from path_metrics import read
        from transfer_cases import generate, paths

        cfg = read(ROOT / "experiments/period-012/configs/transfer.json")
        index = generate(ROOT, cfg)
        self.assertEqual(len(index["samples"]), 48)
        self.assertEqual(sum(len(b["ids"]) for b in index["blocks"].values()), 480)
        self.assertEqual(
            len(set(index["words"]) & set(read(ROOT / "datasets/path-sets/v1/senses.json")["words"])), 0
        )
        for a, b in zip(index["samples"][::2], index["samples"][1::2], strict=True):
            left, right = paths(index, a), paths(index, b)
            self.assertEqual(left[0], right[0])
            self.assertEqual(left[0], ("data", "red", a["word"] + ".txt"))
            self.assertEqual(left[5], right[5])
            self.assertEqual(left[10:], right[10:])
            self.assertEqual([x[-1] for x in left[1:5]], [x[-1] for x in right[6:10]])
            self.assertEqual([x[-1] for x in right[1:5]], [x[-1] for x in left[6:10]])

    def test_single_file_baseline_can_help_or_hurt(self):
        from sibling_analysis import contributions

        self.assertEqual(contributions(0.3, 0.1, 0.0, 1e-5)["both"], 0)
        self.assertEqual(contributions(0.3, 0.1, 0.2, 1e-5)["both"], 1)
        self.assertEqual(contributions(0.3, -0.1, 0.0, 1e-5)["both"], 1)
        self.assertEqual(contributions(0.3, -0.1, 0.4, 1e-5)["both"], 0)
        self.assertEqual(contributions(0.1, 0.1, 0.1, 1e-5)["directions"], 0)
