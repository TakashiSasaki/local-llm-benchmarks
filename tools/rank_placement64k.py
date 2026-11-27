"""Rank only matched, capacity-checked and quality-qualified period-006 cells."""
import argparse
import collections
import json
import math
import pathlib
import statistics
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'src'))
from local_llm_benchmarks.study import load, resolve_run, validate_run
from verify_placement64k import verify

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
            if cell['status'] == 'complete':
                groups[cell['candidate']].append(cell)
    return groups


def profile(run_id):
    parent = resolve_run(run_id)
    manifest = load(parent / 'manifest.json')
    config = manifest['config']['profile']
    return (manifest['config']['model']['sha256'], config['runtime_build'], config['runtime_commit'], tuple(config['server_args']), config['mtp'])


def confirmation(group):
    assert len(group) >= 5 and len({cell['repeat'] for cell in group}) == len(group), 'Need at least five distinct confirmation rounds'
    rows = []
    launches = set()
    recipes = set()
    for cell in sorted(group, key=lambda cell: cell['repeat']):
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


def quality(group, recipe=None):
    assert len(group) == 1, 'Need one complete quality run per candidate'
    run_id = group[0]['run']
    parent = resolve_run(run_id)
    manifest = validate_run(parent)
    assert manifest['status'] == 'complete', run_id
    assert recipe is None or profile(run_id) == recipe, 'Timing and quality profiles differ'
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
    scores = {}
    for name in summary['child_runs']:
        child = resolve_run(name)
        assert validate_run(child)['status'] == 'complete', name
        score = load(child / 'summary.json')
        suite, mode = score['benchmark'], score['thinking']
        assert suite in QUALITY_GATES and mode in ('on', 'off') and (suite, mode) not in scores
        assert score['attempted'] == score['expected'] == QUALITY_GATES[suite][0]
        assert suite != 'humaneval' or score['grader_policy'] == 'humaneval-b9453e8-windows-full-module-v1'
        scores[suite, mode] = {'passed': score['passed'], 'attempted': score['attempted'],
                               'output_cap_hits': score['output_cap_hits'], 'run': name}
    assert len(scores) == 4
    return scores


def aggregate(rows):
    measures = {}
    for case in WORKLOADS:
        samples = [evidence['cases'][case] for _, evidence in rows]
        measures[case] = {'seconds': statistics.median(row['seconds'] for row in samples),
                          'ttft': statistics.median(row['ttft'] for row in samples),
                          'seconds_range': [min(row['seconds'] for row in samples), max(row['seconds'] for row in samples)],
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
                    assert evidence['cases'][case]['prompt_sha256'] == base_evidence['cases'][case]['prompt_sha256'], 'Confirmation token IDs differ'
            successful = []
            for cell in limits.get(candidate, []):
                evidence = verify(cell['run'])
                near = evidence['cases'].get('near_limit')
                if near and evidence['sampled_memory_pass'] and near['quality']['passed'] and profile(cell['run']) == recipe:
                    successful.append(cell['run'])
            assert successful, 'No passing boundary retrieval and memory check for this profile'
            scores = quality(qualities.get(candidate, []), recipe)
            for (suite, mode), score in scores.items():
                assert score['passed'] >= control[suite, mode]['passed'] - QUALITY_GATES[suite][1], f'{suite}/{mode} outside quality margin'
            measures = aggregate(rows)
            index = math.prod(measures[case]['seconds'] / baseline[case]['seconds'] for case in WORKLOADS) ** (1 / len(WORKLOADS))
            ranking.append({'candidate': candidate, 'relative_latency': index, 'medians': measures,
                            'min_ram_bytes': min(evidence['min_ram_bytes'] for _, evidence in rows),
                            'peak_gpu_mib': max(evidence['peak_gpu_mib'] for _, evidence in rows),
                            'capacity_runs': successful, 'confirmation_runs': [evidence['run'] for _, evidence in rows],
                            'quality': {f'{suite}/{mode}': score for (suite, mode), score in scores.items()}})
            qualified_rows[candidate] = rows
        except (AssertionError, KeyError, OSError, ValueError) as exc:
            excluded[candidate] = str(exc) or type(exc).__name__
    ranking.sort(key=lambda row: row['relative_latency'])
    recommendation = None
    if ranking:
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
            'excluded': excluded, 'recommendation': recommendation}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--confirmation-block', action='append', required=True)
    parser.add_argument('--capacity-block', action='append', required=True)
    parser.add_argument('--quality-block', action='append', required=True)
    parser.add_argument('--reference', default='iq3m-q8-cpu29-off')
    parser.add_argument('--quality-reference', required=True)
    args = parser.parse_args()
    print(json.dumps(rank(cells(args.confirmation_block), cells(args.capacity_block), cells(args.quality_block), args.reference, args.quality_reference), ensure_ascii=False, indent=2))
