"""Verify the Embedding MCP path-set replies and rescore them offline."""

import argparse
from base64 import b64decode
from collections import Counter
from pathlib import Path
import shutil
import subprocess
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "benchmarks/embedding_study"))
sys.path.insert(0, str(ROOT / "src"))
from path_metrics import (
    aggregation,
    cosine,
    distance,
    read,
    sha,
    summary_pair,
    unit,
    write_table,
)
from local_llm_benchmarks.study import assert_run_writable, now, resolve_run, save, validate_run
from folder_request import DELIM, check_reply, embed_request


def decode(item, identity):
    if item["model_sha256"] != identity["model_sha256"] or item["engine_id"] != identity["engine_id"]:
        raise ValueError("Changed model or engine")
    if item["dimension"] != 768 or item["encoding"] != "f32_base64":
        raise ValueError("Incompatible embedding format")
    v = np.frombuffer(b64decode(item["embedding"], validate=True), dtype="<f4").astype(np.float64)
    if v.shape != (768,) or abs(np.linalg.norm(v) - 1) > 1e-5 or not np.isfinite(v).all():
        raise ValueError("Invalid normalized embedding")
    return v


def job(raw, cfg):
    request = read(raw / "job-request.json")
    names = request["request"]["inputs"]
    identity = request["response"]["identity"]
    assert identity["model_sha256"] == cfg["model_sha256"]
    pages = [read(path) for path in sorted(raw.glob("page-*.json"))]
    items = []
    for p in pages:
        if (
            p["job_id"] != request["response"]["job_id"]
            or p["state"] != "completed"
            or p["done"] != len(names)
        ):
            raise ValueError("A job page was not final")
        items.extend(p["items"])
    if pages[-1]["next_cursor"] is not None or [x["index"] for x in items] != list(range(len(names))):
        raise ValueError("Missing item, unexpected order or duplicate page")
    vectors = {name: decode(item, identity) for name, item in zip(names, items, strict=True)}
    assert len(vectors) == len(names)
    return identity, vectors


def independent(raw, vectors, identity):
    variants = read(raw / "variants.json")

    def mean(items):
        return np.mean([vectors[t] for t in dict.fromkeys(items)], axis=0)

    base = unit(mean(variants["base"]))
    rows = []
    for label, items in variants.items():
        avg = mean(items)
        rows.append(
            {
                "variant": label,
                "inputs": len(items),
                "unique": len(set(items)),
                "raw_norm": float(np.linalg.norm(avg)),
                "cos": cosine(base, avg),
                "l2": distance(base, unit(avg)),
            }
        )
    evidence = read(raw / "endpoints.json")
    sets = []
    for probe in [*evidence["sets"], read(raw / "set-shifted.json")]:
        inputs = probe["request"]["inputs"]
        answer = probe["response"]
        vector = decode(answer, identity)
        sets.append(
            {
                "request": len(inputs),
                "requested_unique": len(set(inputs)),
                "reported": answer["member_count"],
                "set_id": answer["set_id"],
                "to_first16": distance(vector, unit(mean(inputs[:16]))),
                "to_all": distance(vector, unit(mean(inputs))),
            }
        )
    if len(set(variants["base"])) != 100:
        raise ValueError("Incorrect base set")
    return rows, sets


def packed(raw, identity):
    tables = []
    for size, label in ((10, "small"), (100, "large")):
        multiset = {}
        blocks = {}
        values = {}
        methods = ("closed", "6", "open") if size == 10 else ("6", "open")
        for tag in ["base", "reverse", "pair"] if size == 10 else ["base", "reverse", "pair", "inside"]:
            layout = read(raw / (label + "-" + tag + "-layout.json"))["response"]
            starts = [i for i, t in enumerate(layout["tokens"]) if t == "<bos>"]
            ends = [i + 1 for i, t in enumerate(layout["tokens"]) if t == "<eos>"]
            assert (
                len(starts) == len(ends) == size
                and starts[0] == 0
                and ends[-1] == layout["token_count"]
            )
            assert ends[:-1] == starts[1:]
            blocks[tag] = [layout["token_ids"][i:j] for i, j in zip(starts, ends, strict=True)]
            expected = [i for tokens in blocks[tag] for i in range(len(tokens))]
            multiset[tag] = Counter(zip(expected, layout["token_ids"], strict=True))
            for method in methods:
                one = read(raw / (label + "-" + tag + "-" + method + ".json"))
                q, y = one["request"], one["response"]
                assert q["position_ids"] == y["position_ids"] == expected
                assert q["mask"]["layout_id"] == y["layout_id"] == layout["layout_id"]
                requested = len(q["mask"]["rules"])
                resolved = len(y.get("resolved_spans", {}).get("rules", []))
                values[tag, method] = (decode(y, identity), requested, resolved)
        assert blocks["base"] == blocks["reverse"][::-1]
        assert multiset["base"] == multiset["pair"] == multiset["reverse"]
        for method in methods:
            v, req, actual = values["base", method]
            tables.append(
                {
                    "n": size,
                    "method": "lower-06" if method == "6" else method,
                    "token_count": len(expected),
                    "requested_rules": req,
                    "resolved_rules": actual,
                    "complete_rules": int(req == actual),
                    "reverse_l2": distance(v, values["reverse", method][0]),
                    "swap2_l2": distance(v, values["pair", method][0]),
                    "inside_l2": distance(v, values["inside", method][0]) if size == 100 else None,
                }
            )
    return tables


def test_rule_boundary(raw, identity):
    cases = read(raw / "rule-limit.json")
    a, b, c, d = [decode(x["response"], identity) for x in cases]
    return {
        "requested": [len(x["request"]["mask"]["rules"]) for x in cases],
        "reported": [len(x["response"]["resolved_spans"]["rules"]) for x in cases],
        "same_mask_64_65": cases[1]["response"]["mask_id"] == cases[2]["response"]["mask_id"],
        "append_rule_65_l2": distance(c, b),
        "replace_rule_64_l2": distance(d, b),
        "with_effective_rule_vs_short_l2": distance(d, a),
    }


def lexical(raw, identity):
    rows = []
    for path in sorted(raw.glob("sense-*.json")):
        d = read(path)
        anchors = np.stack([decode(x, identity) for x in d["anchor_results"]]).reshape(2, 3, 768)
        centers = unit(unit(anchors).mean(axis=1))
        groups = {}
        layouts = {(t["scope"], t["i"]): t["layout"] for t in d["layouts"]}
        for i, (query, y) in enumerate(zip(d["items"], d["results"], strict=True)):
            key = (query["scope"], query["method"])
            side = query["side"]
            q = query["params"]
            layout = layouts[query["scope"], side]
            if (
                y["index"] != i
                or layout["layout_id"] != y["layout_id"]
                or y["position_ids"] != q["position_ids"]
            ):
                raise ValueError("Misaligned masked batch")
            if len(q["mask"]["rules"]) != len(y["resolved_spans"].get("rules", [])):
                raise ValueError("Unapplied rule in lexical probe")
            span = y["pool_span"]
            content = layout["tokens"][span["start"] : span["end"]]
            if "".join(content) != d["word"]:
                raise ValueError("Target mismatch")
            groups.setdefault(key, {})[side] = decode(y, identity)
        for (scope, method), v in groups.items():
            rows.append(
                {
                    "word": d["word"],
                    "scope": scope,
                    "method": method,
                    **summary_pair(v[0], v[1], centers[0], centers[1], 1e-5),
                }
            )
    if len(rows) != 84:
        raise ValueError(f"Expected 12 words and 7 conditions, got {len(rows)}")
    return rows


def folders(raw, identity):
    variants = read(raw / "variants.json")
    outputs = {}
    words = {}
    for path in sorted(raw.glob("folder-*.json")):
        record = read(path)
        name, canonical, word = record["name"], record["canonical"], record["word"]
        q, y = record["request"], record["response"]
        values = q["input"].split(DELIM)
        if len(values) != len(set(values)) or len(values) != 100:
            raise ValueError("Expected 100 distinct paths")
        original = values if word else variants[name.split("-")[0]]
        layout = {
            "token_ids": record["token_ids"],
            "token_count": y["token_count"],
            "layout_id": y["layout_id"],
        }
        rebuilt, lengths = embed_request(original, layout, canonical, word)
        if rebuilt != q or lengths != record["block_lengths"]:
            raise ValueError(f"Request drift for {name}")
        check_reply(q, y)
        v = decode(y, identity)
        audit = {
            "n": len(values),
            "tokens": len(record["token_ids"]),
            "groups": len(lengths),
            "max_group_tokens": max(lengths),
            "rules": len(q["mask"]["rules"]),
        }
        if word:
            side = int(name[-1])
            brief = read(raw / f"sense-{word}.json")
            target = next(
                x["layout"] for x in brief["layouts"] if x["scope"] == "crossed" and x["i"] == side
            )
            if record["token_ids"][: target["token_count"]] != target["token_ids"]:
                raise ValueError("The ten original paths have changed")
            start, end = y["pool_span"]["start"], y["pool_span"]["end"]
            if "".join(target["tokens"][start:end]) != word:
                raise ValueError(f"Wrong span for {word}")
            words.setdefault(word, {})[side] = (v, audit, values[10:])
        else:
            outputs[name] = (v, audit)
    geometry = []
    for name, (v, audit) in outputs.items():
        baseline = outputs["base-" + name.split("-")[-1]][0]
        geometry.append(
            {"name": name, **audit, "cos": cosine(v, baseline), "l2": distance(v, baseline)}
        )
    senses = []
    for word, sides in words.items():
        a, info, noise = sides[0]
        b, other, more = sides[1]
        if noise != more or info != other:
            raise ValueError("Unexpected change in the neutral files or group sizes")
        anchors = read(raw / f"sense-{word}.json")["anchor_results"]
        centers = unit(
            unit(np.stack([decode(x, identity) for x in anchors]).reshape(2, 3, 768)).mean(axis=1)
        )
        senses.append({"word": word, **info, **summary_pair(a, b, centers[0], centers[1], 1e-5)})
    if len(senses) != 12 or len(geometry) != 9:
        raise ValueError("Incomplete folder collection")
    return geometry, senses


def controls(raw, identity):
    rows = []

    def record(tag, probe, x, y):
        a, b = decode(x, identity), decode(y, identity)
        rows.append(
            {
                "control": tag,
                "probe": probe,
                "exact": int(x["embedding"] == y["embedding"]),
                "cos": cosine(a, b),
                "l2": distance(a, b),
            }
        )

    for path in sorted(raw.glob("sense-*.json")):
        brief = read(path)
        for q, result in zip(brief["items"], brief["results"], strict=True):
            if q["scope"] == "global" and q["method"] == "open":
                name = brief["word"] + "-" + str(q["side"])
                folder = read(raw / f"folder-sense-{name}.json")
                if not folder["request"]["input"].startswith(q["params"]["input"] + DELIM):
                    raise ValueError("Changed first five paths")
                record("same_first_five", name, result, folder["response"])
    if len(rows) != 24:
        raise ValueError(f"Incomplete masked controls, got {len(rows)}")
    return rows


def score(run, config):
    raw = run / "raw"
    identity, vectors = job(raw, config)
    changes, limits = independent(raw, vectors, identity)
    joint = packed(raw, identity)
    boundary = test_rule_boundary(raw, identity)
    senses = lexical(raw, identity)
    geometry, folder_senses = folders(raw, identity)
    checks = controls(raw, identity)
    folder_scores = list(
        aggregation(folder_senses, ["n"], ["directions", "both"], ["mean_margin", "source_l2"])
    )
    grouped = list(
        aggregation(senses, ["scope", "method"], ["directions", "both"], ["mean_margin", "source_l2"])
    )
    dim = read(raw / "endpoints.json")["pair"]["response"]["token_states"]["dimension"]
    status = all(x["complete_rules"] for x in joint) and all(
        x["reported"] == x["requested_unique"] for x in limits
    )
    summary = {
        "outcome": "passed" if status else "partial",
        "headline": f"{len(vectors)} independent paths, 12 sense pairs, checked set and rule counts",
        "engine": identity,
        "job_items": len(vectors),
        "rule_boundary": boundary,
        "token_state_dimension": dim,
        "requested_100": next(x for x in limits if x["request"] == 100),
        "scores": grouped,
        "folder_senses": folder_scores,
    }
    return summary, {
        "independent": changes,
        "packed": joint,
        "set-limits": limits,
        "senses": senses,
        "sense-summary": grouped,
        "folders": geometry,
        "folder-senses": folder_senses,
        "controls": checks,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--mode", required=True, choices=["score", "verify", "finalize"])
    args = parser.parse_args()
    run = resolve_run(args.run)
    m = validate_run(run)
    if m["harness"] != "embedding-mcp" or m["benchmark"] != "path-sets":
        parser.error("Select the MCP path run")
    if args.mode != "verify":
        assert_run_writable(run)
        if m["status"] != "running":
            parser.error("Use an unfinished measurement")
    summary, tables = score(run, m["config"])
    evidence = {p.name: sha(p) for p in sorted((run / "raw").glob("*.json"))}
    out = run / "summaries"
    if args.mode == "score":
        save(run / "summary.json", summary)
        save(run / "configs/raw-sha256.json", evidence)
        for key, rows in tables.items():
            (out / (key + ".csv")).write_bytes(write_table(rows))
    else:
        assert evidence == read(run / "configs/raw-sha256.json")
        assert summary == read(run / "summary.json")
        for name, rows in tables.items():
            assert write_table(rows) == (out / (name + ".csv")).read_bytes(), name
        if args.mode == "finalize":
            paths = [
                Path(__file__).resolve(),
                Path(__file__).resolve().with_name("folder_request.py"),
                ROOT / "benchmarks/embedding_study/path_metrics.py",
                ROOT / "src/local_llm_benchmarks/study.py",
                ROOT / "src/local_llm_benchmarks/periods.py",
            ]
            paths.extend(ROOT / k for k in m["config"]["inputs_sha256"])
            files = {}
            for path in paths:
                name = path.relative_to(ROOT).as_posix()
                target = run / "source" / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
                files[name] = sha(target)
            for name, expected in m["config"]["inputs_sha256"].items():
                assert files[name] == expected
            head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
            save(
                run / "source-manifest.json",
                {
                    "files": files,
                    "git_commit": head,
                    "git_dirty": bool(
                        subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT)
                    ),
                },
            )
            m.update(status="complete", finished_at=now())
            save(run / "manifest.json", m)
    print(summary["headline"], summary["outcome"])


if __name__ == "__main__":
    main()
