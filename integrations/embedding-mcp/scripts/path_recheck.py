"""Rescore synthetic MCP requests across two engine revisions without calling the server."""

import argparse
from pathlib import Path
import subprocess

from path_replay import (
    ROOT,
    decode,
    read,
    sha,
    distance,
    cosine,
    write_table,
    assert_run_writable,
    now,
    resolve_run,
    save,
    validate_run,
)
from folder_request import DELIM, check_reply, embed_request
from path_analysis import add_snapshot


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

    for path in sorted(raw.glob("repeat-*.json")):
        other = read(path)
        base = read(raw / ("original-" + other["original"] + ".json"))
        if (
            base["request"] != other["request"]
            or base["response"]["mask_id"] != other["response"]["mask_id"]
        ):
            raise ValueError("Repeated query differed")
        record("repeat", other["original"], base["response"], other["response"])
    for path in sorted(raw.glob("check-jaguar-*.json")):
        other = read(path)
        _, side, edit = other["name"].split("-")
        base = read(raw / f"original-folder-sense-jaguar-{side}.json")
        base["token_ids"] = read(raw / f"layout-folder-sense-jaguar-{side}.json")["response"][
            "token_ids"
        ]
        expected = base["request"]["input"].split(DELIM)
        if edit == "reverse":
            expected.reverse()
        elif edit == "blue":
            expected[6:10] = [f"/data/blue/control{i}.txt" for i in range(4)]
        else:
            raise ValueError("Unknown control")
        y = other["response"]
        layout = {
            "token_ids": other["token_ids"],
            "token_count": y["token_count"],
            "layout_id": y["layout_id"],
        }
        query, lengths = embed_request(expected, layout, False, "jaguar")
        query["pool_span"] = other["expected"]
        assert query == other["request"] and lengths == other["block_lengths"]
        check_reply(query, y)
        ids = []
        for r in (base, other):
            start, end = r["response"]["resolved_spans"]["pool_span"]
            if r["response"]["pool_span"] != [start, end]:
                raise ValueError("Inconsistent new-engine span")
            ids.append(r["token_ids"][start:end])
        if not ids[0] or ids[0] != ids[1]:
            raise ValueError("Changed target tokens")
        record(edit, "jaguar-" + side, base["response"], y)
        if edit == "reverse":
            auto = read(raw / f"check-auto-jaguar-{side}-match.json")
            request = {**query, "pool_span": {"match_text": "jaguar"}}
            if auto["request"] != request or auto["response"]["pool_span"] != other["expected"]:
                raise ValueError("Automatic target selection changed")
            record("automatic_vs_explicit", "jaguar-" + side, auto["response"], y)

    if len(rows) != 11:
        raise ValueError("Repeated or outside-folder checks missing")
    early = read(raw / "check-match-jaguar-0.json")
    checked = read(raw / "check-auto-jaguar-0-match.json")
    if any(early[k] != checked[k] for k in ("request", "response", "token_ids", "expected")):
        raise ValueError("Rechecking the span with the current return type disagreed")
    return rows


def score(raw, old, cfg):
    identity = read(raw / "engine.json")["metadata"]
    if cfg != identity:
        raise ValueError("Engine preflight mismatch")
    previous = read(old / "job-request.json")["response"]["identity"]
    if previous["engine_id"] == cfg["engine_id"] or previous["model_sha256"] != cfg["model_sha256"]:
        raise ValueError("Expected a changed engine with the same model")
    stale = read(raw / "stale.json")
    if stale["request"] != read(old / "small-base-closed.json")["request"]:
        raise ValueError("Changed stale-layout control")
    versions = []
    packed = {}
    for path in sorted(raw.glob("original-*.json")):
        probe = read(path)
        name = probe["original"]
        base = read(old / (name + ".json"))
        layout = read(raw / ("layout-" + name + ".json"))["response"]
        original_tokens = base.get("token_ids")
        if original_tokens is None:
            original_tokens = read(old / (name.rsplit("-", 1)[0] + "-layout.json"))["response"][
                "token_ids"
            ]
        updated = probe["request"]
        if (
            layout["token_ids"] != original_tokens
            or updated["mask"]["layout_id"] != layout["layout_id"]
        ):
            raise ValueError("Token layout changed")
        expected = base["request"]
        previous_layout = expected["mask"]["layout_id"]
        expected["mask"]["layout_id"] = layout["layout_id"]
        if expected != updated:
            raise ValueError("The two requests must differ only in the layout ID")
        x, y = base["response"], probe["response"]
        if y["position_ids"] != updated["position_ids"] or y["layout_id"] != layout["layout_id"]:
            raise ValueError("Request was not applied")
        before, after = decode(x, previous), decode(y, cfg)
        versions.append(
            {
                "probe": name,
                "tokens": layout["token_count"],
                "layout_changed": int(previous_layout != layout["layout_id"]),
                "requested": len(updated["mask"]["rules"]),
                "resolved": len(y["resolved_spans"].get("rules", [])),
                "exact": int(x["embedding"] == y["embedding"]),
                "l2": distance(before, after),
            }
        )
        packed[name] = after
    if len(versions) != 12:
        raise ValueError("Recheck incomplete")
    control = controls(raw, identity)
    for name in ("small-base-closed", "small-base-6", "small-base-open", "folder-base-grouped"):
        a, b = packed[name], packed[name.replace("base", "reverse")]
        control.append(
            {
                "control": "reverse",
                "probe": name,
                "exact": int(distance(a, b) == 0),
                "cos": cosine(a, b),
                "l2": distance(a, b),
            }
        )
    sets = []
    for n in (16, 17, 100):
        test = read(raw / f"set-{n}.json")
        if len(set(test["request"]["inputs"])) != n:
            raise ValueError("Non-distinct control")
        y = test["response"]
        vector = decode(y, cfg)
        if n == 16:
            first = vector
            names = test["request"]["inputs"]
        if test["request"]["inputs"][:16] != names:
            raise ValueError("The first sixteen must agree")
        sets.append(
            {
                "requested": n,
                "reported": y["member_count"],
                "set_id": y["set_id"],
                "to_first16": distance(vector, first),
            }
        )
    tests = read(raw / "rule-limit.json")["tests"]
    base_tests = read(old / "rule-limit.json")
    for t, prior in zip(tests, base_tests, strict=True):
        q = prior["request"]
        q["mask"]["layout_id"] = t["response"]["layout_id"]
        if q != t["request"]:
            raise ValueError("Rule test changed")
    a, b, c, d = [decode(t["response"], identity) for t in tests]
    reported = [len(t["response"]["resolved_spans"]["rules"]) for t in tests]
    totals = {
        "outcome": "passed"
        if all(r["requested"] == r["reported"] for r in sets) and reported[2] == 65
        else "partial",
        "headline": "Same synthetic requests with new layout IDs after a runtime change",
        "engine": cfg["engine_version"],
        "stale_layout": stale["response"].get("error_code"),
        "reported_rules": reported,
        "append_rule_65": distance(c, b),
        "replace_rule_64": distance(d, b),
        "short_rule_control": distance(d, a),
        "same_bytes_across_versions": sum(r["exact"] for r in versions),
        "same_bytes_within_version": sum(r["exact"] for r in control if r["control"] == "repeat"),
    }
    return totals, {"versions": versions, "controls": control, "set-limits": sets}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--mode", choices=["score", "verify", "finalize"], required=True)
    args = parser.parse_args()
    run = resolve_run(args.run)
    m = validate_run(run)
    if m["benchmark"] != "path-set-recheck" or m["harness"] != "embedding-mcp":
        parser.error("Specify the MCP recheck")
    if args.mode != "verify":
        assert_run_writable(run)
        if m["status"] != "running":
            parser.error("A running run is required")
    old = resolve_run(m["config"]["original_run"]) / "raw"
    summary, tables = score(run / "raw", old, m["config"])
    hashes = {
        p.relative_to(ROOT).as_posix(): sha(p)
        for d in [run / "raw", old]
        for p in sorted(d.glob("*.json"))
    }
    if args.mode == "score":
        save(run / "summary.json", summary)
        save(run / "configs/raw-sha256.json", hashes)
        for key, rows in tables.items():
            (run / "summaries" / (key + ".csv")).write_bytes(write_table(rows))
    else:
        if hashes != read(run / "configs/raw-sha256.json") or summary != read(run / "summary.json"):
            raise ValueError("Changed evidence")
        for key, rows in tables.items():
            if (run / "summaries" / (key + ".csv")).read_bytes() != write_table(rows):
                raise ValueError("Changed replay")
        if args.mode == "finalize":
            here = Path(__file__).resolve().parent
            files = [here / k for k in ("path_recheck.py", "path_replay.py", "folder_request.py")]
            files.extend(
                ROOT / "benchmarks/embedding_study" / k for k in ("path_analysis.py", "path_metrics.py")
            )
            files.extend(ROOT / "src/local_llm_benchmarks" / k for k in ("study.py", "periods.py"))
            if not (run / "source-manifest.json").exists():
                head = subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
                ).strip()
                dirty = bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT))
                save(
                    run / "source-manifest.json", {"git_commit": head, "git_dirty": dirty, "files": {}}
                )
            add_snapshot(run, files)
            m.update(status="complete", finished_at=now())
            save(run / "manifest.json", m)
    print(summary)


if __name__ == "__main__":
    main()
