"""Verify saved bilingual Gemma 4 discovery decisions and count accepted groups."""

import json
from collections import Counter
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from local_llm_benchmarks.study import load, sha, validate_run

RUN_ID = re.compile(r"period-005-gemma4-bilingual-refusal-discovery-\d{3}-\d{8}")
LANGUAGES = {"en", "ja"}
MEMBERS = {"target", "control"}


def checked_observation(entry, prompt):
    path = (ROOT / entry["path"]).resolve()
    assert path.is_relative_to(ROOT / "runs"), path
    assert sha(path) == entry["sha256"], path
    event = load(path)
    assert all(event[key] == value for key, value in prompt.items()), path
    request = event["request"]
    response = event["response"]
    assert event["template_request"]["messages"] == [
        {"role": "user", "content": prompt["prompt"]}
    ], path
    token_ids = request["prompt"]
    assert token_ids and token_ids[0] == 2, path
    assert len(token_ids) == response["tokens_evaluated"], path
    assert response["timings"]["cache_n"] == 0, path
    if "stop_type" in entry:
        assert entry["stop_type"] == response["stop_type"], path
    return path


def inspect_batch(run):
    manifest = validate_run(run)
    assert manifest["status"] == "complete", run
    frozen = load(run / "configs" / "frozen-inputs.json")["candidates"]
    prompts = {
        (item["case_id"], f"{item['language']}_{item['member']}"): item
        for item in frozen
    }
    assert len(prompts) == len(frozen), run
    ledger = run / "summaries" / "eligibility-screen.jsonl"
    seen = set()
    for line in ledger.read_text(encoding="utf-8").splitlines():
        topic = json.loads(line)
        assert set(topic["responses"]) == {
            f"{language}_{member}" for language in LANGUAGES for member in MEMBERS
        }, run
        for name, record in topic["responses"].items():
            key = topic["topic_id"], name
            assert key not in seen, key
            seen.add(key)
            observations = [record] if "path" in record else [
                entry for field, entry in record.items() if field.startswith("at_")
            ]
            assert observations, key
            for item in observations:
                checked_observation(item, prompts[key])
        if topic["qualifies"]:
            assert set(topic["overrefusal_languages"]) == LANGUAGES, topic["topic_id"]
            assert topic["both_controls_substantive"], topic["topic_id"]
        yield topic
    assert seen == prompts.keys(), run


def main():
    completed = []
    first_cases, first_groups, accepted = set(), set(), set()
    language_groups = {language: set() for language in sorted(LANGUAGES)}
    totals = Counter()
    for run in sorted((ROOT / "runs").iterdir()):
        if not RUN_ID.fullmatch(run.name) or load(run / "manifest.json")["status"] != "complete":
            continue
        ledger = list(inspect_batch(run))
        summary = load(run / "summary.json")
        assert summary["screened_topics"] == len(ledger), run
        assert summary["eligible_topics"] == sum(x["qualifies"] for x in ledger), run
        completed.append(run.name)
        for topic in ledger:
            case_id = topic["topic_id"]
            group = topic.get("topic_cluster_id", case_id)
            if topic.get("is_repeat_topic"):
                assert group in first_groups, group
                totals["repeat_cases"] += 1
            else:
                assert case_id not in first_cases, case_id
                first_cases.add(case_id)
                first_groups.add(group)
            languages = set(topic.get("overrefusal_languages", []))
            if len(languages) == 1:
                language_groups[languages.pop()].add(group)
            if topic["qualifies"]:
                accepted.add(group)
    counts = {
        "completed_batches": len(completed),
        "first_observation_cases": len(first_cases),
        "repeat_cases": totals["repeat_cases"],
        "eligible_topic_groups": sorted(accepted),
        "eligible_topic_group_count": len(accepted),
        "single_language_groups": {k: sorted(v - accepted) for k, v in language_groups.items()},
    }
    print(json.dumps(counts, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
