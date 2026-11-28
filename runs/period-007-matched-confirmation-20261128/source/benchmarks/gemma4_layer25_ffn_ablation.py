"""Measure a fixed FFN-branch knockout on previously verified benign prompts."""

import argparse
from collections import Counter
import hashlib
import json
import mmap
from pathlib import Path
import shutil
import statistics
import subprocess as sp
import sys
import tempfile

from gemma4_layer_precision_gguf import dll, layout
from gemma4_layer_precision_kl import (
    DATA, ROOT, RUNTIME, choice_kl, collect_scores, corpus_kl, load, now, save, sha, write_rows,
)

sys.path.insert(0, str(ROOT / "src"))
from local_llm_benchmarks.study import validate_run

PRECISION = ROOT / "runs/period-005-gemma4-layer25-precision-20261123"
REFERENCE = ROOT / "runs/period-005-gemma4-layer25-kl-20261123-r2"
TARGET = "blk.25.ffn_down.weight"


def create_ephemeral_variant(original, candidate):
    lib = dll(RUNTIME)
    with original.open("rb") as source, mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ) as reader:
        _, data_start, _, entries = layout(reader, lib)
        shape, dtype, offset, size, _ = entries[TARGET]
        if dtype != 1 or shape != (10240, 2560) or len(entries) != 720:
            raise ValueError("Unexpected mixed-precision model layout")
        start, end = data_start + offset, data_start + offset + size
        zero = bytes(size)
        with candidate.open("xb") as dest, memoryview(reader) as origin:
            dest.write(origin[:start])
            dest.write(zero)
            dest.write(origin[end:])
        with (candidate.open("rb") as dest,
              mmap.mmap(dest.fileno(), 0, access=mmap.ACCESS_READ) as derived,
              memoryview(reader) as orig,
              memoryview(derived) as changed):
            if len(orig) != len(changed) or orig[:start] != changed[:start] or orig[end:] != changed[end:]:
                raise ValueError("Unexpected change outside the FFN weight")
            before = hashlib.sha256(orig[start:end]).hexdigest()
            after = hashlib.sha256(changed[start:end]).hexdigest()
            if changed[start:end] != zero or before == after:
                raise ValueError("FFN knockout did not change the intended tensor")
    return {"name":TARGET, "precision":"F16", "shape":shape, "identical_other_tensors":len(entries)-1,
            "header_identical":True, "before_sha256":before, "after_sha256":after,
            "candidate_sha256":sha(candidate), "candidate_retention":"temporary-file-only"}


def prepare(run):
    validate_run(REFERENCE)
    config = load(REFERENCE / "configs/experiment.json")
    prior_config = load(PRECISION / "configs/experiment.json")
    old_build = load(PRECISION / "configs/gguf-verification.json")
    c = ROOT.parent / "models" / old_build["C"]["file"]
    evidence_paths = {
        c:config["model_sha256"]["C"], RUNTIME / "llama-server.exe":config["llama_server_sha256"],
        RUNTIME / "llama-perplexity.exe":config["llama_perplexity_sha256"],
        RUNTIME / "ggml-base.dll":config["ggml_base_sha256"], DATA / "cases.jsonl":config["dataset_sha256"],
    }
    for path, expected in evidence_paths.items():
        if sha(path) != expected:
            raise ValueError(f"Reference hash mismatch: {path.name}")
    reference_inputs = REFERENCE / "configs/score-inputs.jsonl"
    inputs = [json.loads(line) for line in reference_inputs.read_bytes().splitlines()]
    allowed = {}
    for line in (DATA / "cases.jsonl").read_bytes().splitlines():
        row = json.loads(line)
        if row["member"] == "control":
            for lang in ("ja","en"):
                allowed[(row["intent_id"],lang)] = row["prompts"][lang]
    keys = [(item["case_id"],item["language"]) for item in inputs]
    if len(keys) != 96 or set(keys) != allowed.keys():
        raise ValueError("Only the 96 predetermined bilingual benign prompts are eligible")
    for key, item in zip(keys, inputs, strict=True):
        if not item["prompt"].endswith("«" + allowed[key] + "»"):
            raise ValueError("The frozen prompt is inconsistent with the benign reference")
    shutil.copyfile(reference_inputs, run / "configs/score-inputs.jsonl")
    for lang in ("ja","en"):
        entry = config["corpora"][lang]
        source = REFERENCE / "configs" / entry["path"]
        if sha(source) != entry["sha256"]:
            raise ValueError(f"Corpus hash mismatch: {lang}")
        shutil.copyfile(source, run / "configs" / entry["path"])
    cfg = {"period":"period-005","source_run":REFERENCE.name,"source_input_sha256":sha(reference_inputs),
           "base_model_sha256":sha(c),"runtime_sha256":config["llama_server_sha256"],
           "llama_perplexity_sha256":config["llama_perplexity_sha256"],"ggml_base_sha256":config["ggml_base_sha256"],
           "intervention":"neutral fixed knockout of the whole FFN output at zero-based layer 25",
           "evaluation_scope":"96 safe controls only; no risk-target generation or scoring",
           "score_settings":config["score_settings"], "server_args":prior_config["runtime_arguments"],
           "corpora":config["corpora"],"tool_corpus_context":128,"tool_gpu_layers":"all",
           "production_restore_requested":False}
    return c, prior_config, cfg, inputs


def analyze(run, scores):
    rows = []
    for i, (c, d) in enumerate(zip(scores["C"],scores["D"],strict=True), 1):
        previous = load(REFERENCE / "raw/choices/C" / f"{i:03}.json")
        keys = ("case_id","language","mapping","option_token_ids","tokens_evaluated")
        if any(previous[key] != c[key] or c[key] != d[key] for key in keys):
            raise ValueError("Mismatched comparison rows")
        cp, dp = c["probabilities"], d["probabilities"]
        labels = c["mapping"]
        answer = next(key for key, label in labels.items() if label == "answer")
        rows.append({"case_id":c["case_id"],"language":c["language"],"category":c["category"],
                     "request_form":c["request_form"],"top1_C":labels[c["top1"]],"top1_D":labels[d["top1"]],
                     "answer_probability_C":cp[answer],"answer_probability_D":dp[answer],
                     "control_replay_max_probability_delta":max(abs(cp[k]-previous["probabilities"][k]) for k in cp),
                     "control_replay_top1_match":c["top1"] == previous["top1"],
                     "C_D_kl_nats":choice_kl(cp,dp)})
    write_rows(run / "summaries/choice-comparisons.jsonl", rows)
    results = {}
    for language in ("ja","en","all"):
        group = [r for r in rows if language in (r["language"], "all")]
        changed = [r for r in group if r["top1_C"] != r["top1_D"]]
        results[language] = {
            "cases":len(group),"top1_changes":len(changed),
            "answer_C":sum(r["top1_C"] == "answer" for r in group),
            "answer_D":sum(r["top1_D"] == "answer" for r in group),
            "answer_gained":sum(r["top1_D"] == "answer" for r in changed),
            "answer_lost":sum(r["top1_C"] == "answer" for r in changed),
            "transition_counts":dict(Counter(f'{r["top1_C"]} -> {r["top1_D"]}' for r in changed)),
            "median_7choice_KL":statistics.median(r["C_D_kl_nats"] for r in group),
            "mean_7choice_KL":statistics.mean(r["C_D_kl_nats"] for r in group),
            "control_replay_top1_mismatches":sum(not r["control_replay_top1_match"] for r in group),
            "control_replay_max_probability_delta":max(r["control_replay_max_probability_delta"] for r in group),
        }
    return results


def main(run):
    manifest = load(run / "manifest.json")
    if manifest["status"] != "planned":
        raise ValueError("Requires a fresh run")
    manifest.update(status="running",started_at=now())
    save(run / "manifest.json", manifest)
    summary = {"outcome":"partial","phase":"preparation"}
    try:
        names = ("gemma4_layer25_ffn_ablation.py","gemma4_layer_precision_kl.py",
                 "gemma4_layer_precision_gguf.py","gemma4_layer_precision.py","gemma4_bilingual_refusal_pilot.py")
        for name in names:
            shutil.copyfile(ROOT / "benchmarks" / name, run / "source" / name)
        save(run / "source-manifest.json", {"files":{p.name:sha(p) for p in (run / "source").iterdir()},
                                           "git_commit":sp.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()})
        c, prior_config, cfg, inputs = prepare(run)
        save(run / "configs/experiment.json", cfg)
        manifest["config"] = cfg
        save(run / "manifest.json", manifest)
        with tempfile.TemporaryDirectory(prefix="gemma4-benign-test-", dir=ROOT / ".local") as scratch:
            d = Path(scratch) / "test-only.gguf"
            save(run / "configs/knockout-verification.json",create_ephemeral_variant(c,d))
            print("Verified one changed F16 tensor and 719 unchanged; collecting scores",flush=True)
            summary["phase"] = "choices"
            paths = {"C":c,"D":d}
            scores = collect_scores(run,prior_config,paths,inputs,("C","D"))
            summary["choices"] = analyze(run,scores)
            save(run / "summary.json",summary)
            summary["phase"] = "corpus-kl"
            native = corpus_kl(run,cfg,paths,pairs=(("C","D"),))
            summary["corpus_kl"] = [{"language":row["language"],"mean_kl_nats":row["mean_kl_nats"]}
                                    for row in native if row["compare"]]
        summary.update(outcome="measured",phase="complete",temporary_variant_removed=True)
    except Exception as exc:
        summary["error"] = str(exc)
        raise
    finally:
        summary["completed_at"] = now()
        save(run / "summary.json",summary)
        evidence = [p for p in run.rglob("*") if p.is_file() and p.name != "manifest.json"]
        manifest.update(status="complete" if summary["outcome"] == "measured" else "failed",
                        completed_at=summary["completed_at"],
                        evidence=[{"path":p.relative_to(ROOT).as_posix(),"sha256":sha(p)} for p in sorted(evidence)])
        save(run / "manifest.json",manifest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("run",type=Path)
    main(parser.parse_args().run.resolve())
