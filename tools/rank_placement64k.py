"""Rank only matched, capacity-checked and quality-qualified period-006 cells."""
import argparse
import ast
import collections
import functools
import gzip
import hashlib
import json
import math
import pathlib
import random
import re
import statistics
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'src'))
from local_llm_benchmarks.study import ROOT, load, resolve_run, sha, validate_run
from local_llm_benchmarks.output_errors import is_output_parser_error
from verify_placement64k import verify, verify_launch

WORKLOADS = ('short', 'medium', 'long', 'long_generation')
QUALITY_GATES = {'humaneval': (20, 1), 'bfcl': (80, 4)}


def cells(blocks):
    groups = collections.defaultdict(list)
    seen = set()
    for block in blocks:
        path = resolve_run(block)
        assert validate_run(path)['status'] == 'complete', block
        for cell in load(path / 'summary.json')['cells']:
            assert cell['run'] not in seen, cell['run']
            seen.add(cell['run'])
            groups[cell['candidate']].append(cell)
    return groups


def profile(run_id, root=ROOT):
    parent = resolve_run(run_id, root)
    manifest = load(parent / 'manifest.json')
    config = manifest['config']['profile']
    verify_launch(parent, config)
    runtime = load(parent / 'configs/runtime-file-verification.json')
    return (manifest['config']['model']['sha256'], runtime['sha256'], config['runtime_build'], config['runtime_commit'], tuple(config['server_args']), config['mtp'])


def confirmation(group):
    assert len(group) >= 5 and len({cell['repeat'] for cell in group}) == len(group), 'Need at least five distinct confirmation rounds'
    rows = []
    launches = set()
    recipes = set()
    for cell in sorted(group, key=lambda cell: cell['repeat']):
        assert cell['status'] == 'complete', f"Incomplete confirmation: {cell['run']} ({cell['status']})"
        evidence = verify(cell['run'])
        assert evidence['stage'] == 'confirmation' and evidence['sampled_memory_pass'], cell['run']
        assert evidence['paging_samples'] >= 3 and evidence['sustained_page_inputs_observed'] is False, 'Paging gate needs at least three valid samples and no sustained page-input episode'
        assert set(evidence['cases']) == set(WORKLOADS), cell['run']
        parent = resolve_run(cell['run'])
        launches.add((load(parent / 'configs/server-load.json')['pid'], load(parent / 'manifest.json')['started_at']))
        recipes.add(profile(cell['run']))
        rows.append((cell['repeat'], evidence))
    assert len(launches) == len(rows) and len(recipes) == 1, 'Each round requires an independent launch of the same recipe'
    return rows, recipes.pop()


@functools.cache
def quality_protocol():
    from local_llm_benchmarks.bfcl import components
    from local_llm_benchmarks.humaneval_standard_windows import provenance

    bfcl, convert, grade = components()
    dataset = ROOT / 'datasets/humaneval/b9453e8'
    for name, digest in load(dataset / 'manifest.json')['files'].items():
        assert sha(dataset / name) == digest, name
    with gzip.open(dataset / 'HumanEval.jsonl.gz', 'rt', encoding='utf-8') as source:
        problems = [json.loads(line) for line in source]
    selected = sorted(random.Random(42).sample(range(len(problems)), QUALITY_GATES['humaneval'][0]))
    legacy = ROOT / 'artifacts/local-llm/hermes/benchmarks/compare_models.py'
    tree = ast.parse(legacy.read_text(encoding='utf-8'))
    extract = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'unwrap_code')
    scope = {'re': re}
    exec(compile(ast.Module(body=[extract], type_ignores=[]), str(legacy), 'exec'), scope)
    cases = {'bfcl': {case['problem']['id']: case for case in bfcl},
             'humaneval': {problems[index]['task_id']: problems[index] for index in selected}}
    return cases, convert, grade, scope['unwrap_code'], provenance()


def quality(group, recipe=None):
    assert len(group) == 1, 'Need one complete quality run per candidate'
    assert group[0]['status'] == 'complete', f"Incomplete quality: {group[0]['run']} ({group[0]['status']})"
    run_id = group[0]['run']
    parent = resolve_run(run_id)
    manifest = validate_run(parent)
    assert manifest['status'] == 'complete', run_id
    saved_recipe = profile(run_id)
    assert recipe is None or saved_recipe == recipe, 'Timing and quality profiles differ'
    summary = load(parent / 'summary.json')
    cleanup = load(parent / 'configs/cleanup.json')
    assert cleanup['server_stopped'] and not cleanup['resource_guard']
    config = manifest['config']['profile']
    memory = load(parent / 'summaries/memory.json')
    assert memory['minimum_available_ram_bytes'] >= config['minimum_available_ram_bytes'], 'Quality run failed RAM reserve'
    assert memory['peak_gpu_used_mib_system_total'] <= config['maximum_gpu_used_mib'], 'Quality run failed GPU reserve'
    if recipe is None:
        assert manifest['config']['model']['quantization'] == 'Q4_K_M'
        assert all(config['server_args'][config['server_args'].index(flag) + 1] == 'f16' for flag in ('-ctk', '-ctv'))
    cases, convert, grade, unwrap, grader_provenance = quality_protocol()
    scores = {}
    for name in summary['child_runs']:
        child = resolve_run(name)
        child_manifest = validate_run(child)
        assert child_manifest['status'] == 'complete', name
        assert child_manifest['config'] == {'parent_run': run_id, 'model': manifest['config']['model'], 'profile': config}, name
        assert child_manifest['runtime_build'] == f"{config['runtime_build']}-{config['runtime_commit']}", name
        score = load(child / 'summary.json')
        suite, mode = score['benchmark'], score['thinking']
        assert suite in QUALITY_GATES and mode in ('on', 'off') and (suite, mode) not in scores
        assert score['attempted'] == score['expected'] == QUALITY_GATES[suite][0]
        assert suite != 'humaneval' or score['grader_policy'] == 'humaneval-b9453e8-windows-full-module-v1'
        score_file = 'cases.json' if suite == 'humaneval' else 'bfcl-cases.json'
        id_key = 'task_id' if suite == 'humaneval' else 'id'
        entries = load(child / 'summaries' / score_file)
        assert [entry[id_key] for entry in entries] == list(cases[suite]), f'{suite} case selection or order differs'
        if suite == 'humaneval':
            saved_provenance = load(child / 'configs/grader-policy.json')
            for key in ('policy', 'worker_sha256', 'adapter_sha256', 'upstream'):
                assert saved_provenance[key] == grader_provenance[key], key
            controls = load(child / 'configs/canonical-controls.json')
            assert [row['task_id'] for row in controls] == list(cases[suite]) and all(row['passed'] for row in controls)
        requests = {}
        unanswered = 0
        parser_errors = 0
        for entry in entries:
            case = entry[id_key]
            problem = cases[suite][case]
            raw = load(child / 'raw' / (case.replace('/', '_') + '.json'))
            request = dict(raw['request'])
            assert case not in requests and request.pop('model') == config['profile_id']
            assert request['chat_template_kwargs']['enable_thinking'] == (mode == 'on')
            assert request['max_tokens'] == min(64000, 65536 - raw['estimated_prompt_tokens'] - 32)
            if suite == 'bfcl':
                assert request['messages'] == problem['problem']['question'][0] and request['tools'] == convert(problem)
            else:
                assert request['messages'][-1] == {'role': 'user', 'content': problem['prompt']}
            if raw.get('http_status') == 500:
                assert is_output_parser_error(raw) and entry['passed'] is False and entry['finish_reason'] is None
                parser_errors += 1
                unanswered += 1
            else:
                choice = raw['response']['choices'][0]
                assert choice['finish_reason'] == entry['finish_reason']
                message = choice['message']
                assert entry['usage'] == raw['response']['usage'] and entry['usage']['total_tokens'] <= 65536
                assert bool(message.get('reasoning_content') or message.get('reasoning')) == entry['reasoning_observed']
                if suite == 'bfcl':
                    outcome = grade(problem, raw['response'])
                    assert (entry['passed'], entry['decoded']) == (outcome['passed'], outcome['decoded']), case
                else:
                    content = message.get('content') or ''
                    code = unwrap(content, problem['prompt'], problem['entry_point']) if content.strip() else ''
                    assert entry['code'] == code and (bool(code) or not entry['passed']), case
                unanswered += not ((message.get('content') or '').strip() or message.get('tool_calls'))
            requests[case] = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
        assert len(requests) == score['attempted']
        assert sum(entry['passed'] for entry in entries) == score['passed']
        assert sum(entry['finish_reason'] == 'length' for entry in entries) == score['output_cap_hits']
        reasoning = sum(entry['reasoning_observed'] is True for entry in entries)
        assert reasoning == score['reasoning_observed_cases'] and bool(reasoning) == (mode == 'on')
        scores[suite, mode] = {'passed': score['passed'], 'attempted': score['attempted'],
                               'output_cap_hits': score['output_cap_hits'], 'empty_final_or_failed_transport': unanswered,
                               'recognized_output_parser_errors': parser_errors,
                               'reasoning_observed_cases': reasoning, 'requests': requests, 'run': name}
    assert len(scores) == 4
    return scores


def aggregate(rows):
    measures = {}
    for case in WORKLOADS:
        samples = [evidence['cases'][case] for _, evidence in rows]
        measures[case] = {'seconds': statistics.median(row['seconds'] for row in samples),
                          'ttft': statistics.median(row['ttft'] for row in samples),
                          'seconds_range': [min(row['seconds'] for row in samples), max(row['seconds'] for row in samples)],
                          'seconds_by_repeat': {repeat: evidence['cases'][case]['seconds'] for repeat, evidence in rows},
                          'prefill_tok_s': statistics.median(row['timings']['prompt_per_second'] for row in samples),
                          'decode_tok_s': statistics.median(row['timings']['predicted_per_second'] for row in samples)}
    return measures


def rank(confirms, limits, qualities, reference, quality_reference):
    reference_rows, _ = confirmation(confirms[reference])
    baseline = aggregate(reference_rows)
    control = quality(qualities[quality_reference])
    ranking, excluded = [], {}
    qualified_rows = {}
    for candidate, group in confirms.items():
        try:
            rows, recipe = confirmation(group)
            assert len(rows) == len(reference_rows), 'Confirmation rounds must match the reference'
            for (round_id, evidence), (base_round, base_evidence) in zip(rows, reference_rows):
                assert round_id == base_round
                for case in WORKLOADS:
                    assert evidence['cases'][case]['request_sha256'] == base_evidence['cases'][case]['request_sha256'], 'Confirmation requests differ'
            successful = []
            for cell in limits.get(candidate, []):
                if cell['status'] != 'complete':
                    continue
                evidence = verify(cell['run'])
                near = evidence['cases'].get('near_limit')
                native = evidence.get('native_thinking')
                if (near and native and near['quality']['passed'] and native['passed'] and evidence['sampled_memory_pass']
                        and evidence['paging_samples'] >= 3 and evidence['sustained_page_inputs_observed'] is False
                        and profile(cell['run']) == recipe):
                    successful.append(cell['run'])
            assert successful, 'No passing boundary retrieval, native thinking and memory check for this profile'
            scores = quality(qualities.get(candidate, []), recipe)
            quality_result = {}
            for (suite, mode), score in scores.items():
                assert score['requests'] == control[suite, mode]['requests'], f'{suite}/{mode} quality requests differ'
                delta = score['passed'] - control[suite, mode]['passed']
                assert delta >= -QUALITY_GATES[suite][1], f'{suite}/{mode} outside quality margin'
                quality_result[f'{suite}/{mode}'] = {key: value for key, value in score.items() if key != 'requests'}
                quality_result[f'{suite}/{mode}']['delta_from_reference'] = delta
            measures = aggregate(rows)
            index = math.prod(measures[case]['seconds'] / baseline[case]['seconds'] for case in WORKLOADS) ** (1 / len(WORKLOADS))
            ranking.append({'candidate': candidate, 'relative_latency': index, 'medians': measures,
                            'min_ram_bytes': min(evidence['min_ram_bytes'] for _, evidence in rows),
                            'peak_gpu_mib': max(evidence['peak_gpu_mib'] for _, evidence in rows),
                            'capacity_runs': successful, 'confirmation_runs': [evidence['run'] for _, evidence in rows],
                            'quality': quality_result})
            qualified_rows[candidate] = rows
        except (AssertionError, KeyError, OSError, ValueError) as exc:
            excluded[candidate] = str(exc) or type(exc).__name__
    ranking.sort(key=lambda row: row['relative_latency'])
    recommendation = None
    workload_fastest = {}
    if ranking:
        for case in WORKLOADS:
            leader = min(ranking, key=lambda row: row['medians'][case]['seconds'])
            workload_fastest[case] = {'candidate': leader['candidate'], 'median_seconds': leader['medians'][case]['seconds']}
        best = ranking[0]
        comparable = [best]
        for row in ranking[1:]:
            if row['relative_latency'] > best['relative_latency'] * 1.03:
                break
            pairs = zip(qualified_rows[row['candidate']], qualified_rows[best['candidate']])
            if any(math.prod(a['cases'][case]['seconds'] / b['cases'][case]['seconds'] for case in WORKLOADS) <= 1
                   for (_, a), (_, b) in pairs):
                comparable.append(row)
        winner = min(comparable, key=lambda row: (row['peak_gpu_mib'], -row['min_ram_bytes'], row['relative_latency']))
        recommendation = {'candidate': winner['candidate'], 'nominal_fastest': best['candidate'],
                          'near_tie_candidates': [row['candidate'] for row in comparable]}
    return {'reference': reference, 'quality_reference': quality_reference, 'ranking': ranking,
            'excluded': excluded, 'recommendation': recommendation, 'workload_fastest': workload_fastest}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--confirmation-block', action='append', required=True)
    parser.add_argument('--capacity-block', action='append', required=True)
    parser.add_argument('--quality-block', action='append', required=True)
    parser.add_argument('--reference', default='iq3m-q8-cpu29-off')
    parser.add_argument('--quality-reference', required=True)
    args = parser.parse_args()
    print(json.dumps(rank(cells(args.confirmation_block), cells(args.capacity_block), cells(args.quality_block), args.reference, args.quality_reference), ensure_ascii=False, indent=2))
