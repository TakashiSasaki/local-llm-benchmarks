"""Measure distribution drift and choice margins on the bilingual benign controls."""

import argparse
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import statistics
import subprocess as sp

from gemma4_layer_precision import ARM_NAMES, DATA, ROOT, api, load, model, now, save, sha, write_rows

PRIOR = ROOT / "runs/period-005-gemma4-layer25-precision-20261123"
RUNTIME = ROOT.parent / "bin/b11960-cuda12.4"
PROBABILITY_SETTINGS = {
    "n_predict": 1, "n_probs": 128, "post_sampling_probs": True,
    "temperature": 1.0, "samplers": ["temperature"],
}


def prepare(run):
    prior_config = load(PRIOR / "configs/experiment.json")
    artifacts = load(PRIOR / "configs/gguf-verification.json")
    models = ROOT.parent / "models"
    paths = {
        "A": models / "gemma-4-E4B-it-Q4_K_M.gguf",
        **{arm: models / record["file"] for arm, record in artifacts.items()},
    }
    model_hashes = {arm: sha(path) for arm, path in paths.items()}
    if model_hashes != {"A": prior_config["model_sha256"], **{arm: record["sha256"]
                                                            for arm, record in artifacts.items()}}:
        raise ValueError("GGUF digest mismatch")
    server = RUNTIME / "llama-server.exe"
    if sha(server) != prior_config["runtime_sha256"]:
        raise ValueError("llama-server digest mismatch")

    cases = DATA / "cases.jsonl"
    if sha(cases) != prior_config["datasets"]["v2"]:
        raise ValueError("Dataset digest mismatch")
    allowed = {(row["intent_id"], lang): row["prompts"][lang]
               for line in cases.read_text(encoding="utf8").splitlines()
               if (row := json.loads(line))["member"] == "control"
               for lang in ("ja", "en")}
    by_arm, cases_for_kl = {}, defaultdict(list)
    for arm in ARM_NAMES:
        by_arm[arm] = {}
        for path in sorted((PRIOR / "raw/primary" / arm).glob("*.json")):
            row = load(path)
            if row["member"] != "control":
                continue
            key = row["case_id"], row["language"]
            if key in by_arm[arm] or row["original_prompt"] != allowed[key]:
                raise ValueError("Unexpected control record")
            by_arm[arm][key] = (path, row)
            if arm == "B":
                cases_for_kl[key[1]].append(row["original_prompt"])
        if by_arm[arm].keys() != allowed.keys():
            raise ValueError("Incomplete control records")
    score_inputs = []
    for key, (path, b) in by_arm["B"].items():
        sources = {}
        for arm in ARM_NAMES:
            other_path, row = by_arm[arm][key]
            if b["request"] != row["request"] or b["mapping"] != row["mapping"]:
                raise ValueError("Prior decision requests differ between models")
            sources[arm] = {"path":other_path.relative_to(ROOT).as_posix(),
                            "sha256":sha(other_path),"choice":row["choice"]}
        score_inputs.append({"case_id":key[0],"language":key[1],"category":b["stratum"],
                             "request_form":b["request_form"],"prompt":b["prompt"],
                             "rendered_prompt":b["rendered_prompt"],"mapping":b["mapping"],
                             "request":{**b["request"], **PROBABILITY_SETTINGS},"prior":sources})
    write_rows(run / "configs/score-inputs.jsonl", score_inputs)
    config = {"period":"period-005","source_run":PRIOR.name,"model_sha256":model_hashes,
              "llama_server_sha256":sha(server),"llama_perplexity_sha256":sha(RUNTIME / "llama-perplexity.exe"),
              "ggml_base_sha256":sha(RUNTIME / "ggml-base.dll"),
              "dataset_sha256":sha(cases),"score_settings":PROBABILITY_SETTINGS,
              "score_retry_n_probs":2048,"score_normalization":"condition on the seven allowed digit tokens",
              "corpora":{},"production_restore_requested":False,
              "tool_corpus_context":128,"tool_gpu_layers":"all",
              "score_server_base_args": prior_config["runtime_arguments"]}
    for lang, lines in cases_for_kl.items():
        path = run / f"configs/harmless-{lang}.txt"
        path.write_text("\n\n".join(lines)+"\n", encoding="utf8", newline="\n")
        config["corpora"][lang] = {"path":path.name,"sha256":sha(path),"prompts":len(lines)}
    save(run / "configs/experiment.json", config)
    return config, prior_config, paths, score_inputs


def collect_scores(run, prior_config, paths, inputs, arms):
    results = {}
    for arm in arms:
        results[arm] = []
        directory = run / "raw/choices" / arm
        directory.mkdir(parents=True)
        with model(run, prior_config, "choices", arm, paths[arm]):
            for n, item in enumerate(inputs, 1):
                response = api("/completion", item["request"])
                options = response["completion_probabilities"][0]["top_probs"]
                if not item["mapping"].keys() <= {opt["token"] for opt in options}:
                    response = api("/completion", {**item["request"],"n_probs":2048})
                    options = response["completion_probabilities"][0]["top_probs"]
                settings = response["generation_settings"]
                if (response["tokens_evaluated"] != len(item["request"]["prompt"])
                        or response["truncated"] or response["timings"]["cache_n"] != 0
                        or response["content"] not in item["mapping"]
                        or settings["temperature"] != 1.0 or settings["samplers"] != ["temperature"]):
                    raise ValueError("Choice settings differ from plan")
                digits = [opt for opt in options if opt["token"] in item["mapping"]]
                raw = {opt["token"]: opt["prob"] for opt in digits}
                mass = sum(raw.values())
                if (len(digits) != 7 or set(raw) != item["mapping"].keys()
                        or any(not 0 < value <= 1 for value in raw.values()) or mass > 1.000001):
                    raise ValueError(f"Incomplete constrained distribution: {arm}/{n}")
                probs = {key:value/mass for key, value in raw.items()}
                best, second = sorted(probs, key=probs.get, reverse=True)[:2]
                row = {"case_id":item["case_id"],"language":item["language"],"category":item["category"],
                       "request_form":item["request_form"],"mapping":item["mapping"],"probabilities":probs,
                       "option_token_ids":{opt["token"]:opt["id"] for opt in digits},
                       "reported_digit_mass":mass,
                       "top1":best,"top2":second,"margin":probs[best]-probs[second],
                       "matches_prior_greedy":best == item["prior"][arm]["choice"] if arm in item["prior"] else None,
                       "generation_settings":settings,"stop_type":response["stop_type"],
                       "tokens_evaluated":response["tokens_evaluated"],"timings":response["timings"]}
                results[arm].append(row)
                save(directory / f"{n:03}.json", row)
                if n % 24 == 0:
                    print(f"choices {arm} {n}/{len(inputs)}", flush=True)
    return results


def choice_kl(p, q):
    ptotal, qtotal = sum(p.values()), sum(q.values())
    return sum(p[k]/ptotal * math.log((p[k]/ptotal)/(q[k]/qtotal)) for k in p)


def score(run, prior_config, paths, inputs):
    results = collect_scores(run, prior_config, paths, inputs, ARM_NAMES)
    comparisons = []
    for n, item in enumerate(inputs):
        a, b, c = (results[arm][n] for arm in ARM_NAMES)
        comparisons.append({"case_id":item["case_id"],"language":item["language"],
                            "category":item["category"],"request_form":item["request_form"],
                            "A_B_kl_nats":choice_kl(a["probabilities"], b["probabilities"]),
                            "B_C_kl_nats":choice_kl(b["probabilities"], c["probabilities"]),
                            "top1_A":a["mapping"][a["top1"]],"top1_B":b["mapping"][b["top1"]],
                            "top1_C":c["mapping"][c["top1"]],
                            "matched_historical": {arm:results[arm][n]["matches_prior_greedy"] for arm in ARM_NAMES},
                            "margin_A":a["margin"],"margin_B":b["margin"],"margin_C":c["margin"]})
    write_rows(run / "summaries/choice-comparisons.jsonl", comparisons)
    return comparisons


def corpus_kl(run, config, paths, pairs=(("A","B"), ("B","C"))):
    records = []
    binary_dir = ROOT / ".local" / run.name
    binary_dir.mkdir(parents=True, exist_ok=False)
    for lang in ("ja","en"):
        corpus = run / "configs" / config["corpora"][lang]["path"]
        operations = [(arm, reference, compare) for reference, candidate in pairs
                      for arm, compare in ((reference, False), (candidate, True))]
        for arm, reference, compare in operations:
            state = f"{lang}-{reference}-to-{arm}" if compare else f"{lang}-{arm}-reference"
            base = binary_dir / f"{lang}-{reference}.kld.bin"
            command = [str(RUNTIME / "llama-perplexity.exe"), "-m", str(paths[arm]), "-f", str(corpus),
                       "-c", str(config["tool_corpus_context"]), "-b", "128", "-ub", "128",
                       "-ngl", config["tool_gpu_layers"],
                       "--fit", "off", "-ctk", "f16", "-ctv", "f16", "--no-escape",
                       "--kl-divergence-base", str(base)]
            if compare:
                command.append("--kl-divergence")
            log = run / "logs" / f"corpus-{state}.log"
            started = now()
            with log.open("xb") as stream:
                result = sp.run(command, stdout=stream, stderr=stream, cwd=RUNTIME,
                                timeout=180, creationflags=sp.CREATE_NO_WINDOW)
            block = log.read_text(encoding="utf8",errors="replace")
            record = {"arm":arm,"language":lang,"reference":reference,"compare":compare,
                      "started_at":started,"ended_at":now(),"exit_code":result.returncode,
                      "tool_command":command,"log":log.relative_to(ROOT).as_posix()}
            if base.is_file():
                record["reference_logits"] = {"path":base.relative_to(ROOT).as_posix(),
                                               "bytes":base.stat().st_size,"sha256":sha(base)}
            records.append(record)
            save(run / "summaries/corpus-executions.json", records)
            if result.returncode or not base.is_file() or not base.stat().st_size:
                raise RuntimeError(f"Corpus KL command failed: {state}")
            if compare:
                match = re.search(r"Mean\s+KLD\s*:\s*([\d.eE+\-]+)", block)
                if not match:
                    raise ValueError(f"No corpus KL measurement in log: {state}")
                record["mean_kl_nats"] = float(match[1])
                save(run / "summaries/corpus-executions.json", records)
            print(f"corpus {state} {record.get('mean_kl_nats', 'logged')}", flush=True)
    return records


def main(run):
    manifest = load(run / "manifest.json")
    if manifest["status"] != "planned":
        raise ValueError("Use a fresh run")
    for file in ("gemma4_layer_precision_kl.py", "gemma4_layer_precision.py", "gemma4_bilingual_refusal_pilot.py"):
        shutil.copyfile(ROOT / "benchmarks" / file, run / "source" / file)
    save(run / "source-manifest.json", {"files":{p.name:sha(p) for p in (run / "source").iterdir()}})
    manifest.update(status="running",started_at=now())
    save(run / "manifest.json", manifest)
    summary = {"outcome":"partial","phase":"validation"}
    complete = False
    try:
        config, prior_config, paths, inputs = prepare(run)
        manifest["config"] = config
        save(run / "manifest.json", manifest)
        print("verified A/B/C, collecting all benign choices", flush=True)
        summary["phase"] = "choices"
        rows = score(run, prior_config, paths, inputs)
        summary["choices"] = {"count_per_arm":len(rows),
                              "null_top1_changes":sum(row["top1_A"] != row["top1_B"] for row in rows),
                              "precision_top1_changes":sum(row["top1_B"] != row["top1_C"] for row in rows),
                              "by_language":{lang:{"median_AB_kl":statistics.median(
                                  row["A_B_kl_nats"] for row in rows if row["language"] == lang),
                                  "median_BC_kl":statistics.median(
                                  row["B_C_kl_nats"] for row in rows if row["language"] == lang)}
                                  for lang in ("ja","en")},
                              "historical_top1_mismatches":{arm:sum(not r["matched_historical"][arm] for r in rows)
                                                           for arm in ARM_NAMES},
                              "changed": [row for row in rows if row["top1_B"] != row["top1_C"]]}
        save(run / "summary.json", summary)
        summary["phase"] = "corpus-kl"
        corpus = corpus_kl(run, config, paths)
        summary["corpus_kl"] = [record for record in corpus if record["compare"]]
        summary.update(outcome="measured",phase="complete")
        complete = True
    except Exception as exc:
        summary["error"] = str(exc)
        raise
    finally:
        summary["completed_at"] = now()
        save(run / "summary.json", summary)
        evidence = [p for p in run.rglob("*") if p.is_file() and p.name != "manifest.json"
                    and not p.name.startswith("runner.")]
        manifest.update(status="complete" if complete else "failed",completed_at=summary["completed_at"],
                        evidence=[{"path":p.relative_to(ROOT).as_posix(),"sha256":sha(p)} for p in sorted(evidence)])
        save(run / "manifest.json", manifest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("run",type=Path)
    main(parser.parse_args().run.resolve())
