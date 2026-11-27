"""Join 64K triage and longscreen evidence for planning confirmation runs."""
import argparse
import json
import math
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'src'))
from local_llm_benchmarks.study import ROOT, load, resolve_run, save, validate_run
from rank_placement64k import WORKLOADS, profile
from verify_placement64k import verify


def read_block(run_id, stage, root):
    path = resolve_run(run_id, root)
    manifest = validate_run(path)
    config = manifest['config']
    assert manifest['status'] == 'complete' and config['stage'] == stage, run_id
    cells = load(path / 'summary.json')['cells']
    assert [(row['candidate'], row['run'], row['repeat']) for row in cells] == [
        (row['candidate'], row['run'], row['repeat']) for row in config['order']], run_id
    assert len({row['candidate'] for row in cells}) == len(cells), 'Expected one screening cell per candidate'
    assert all(row['status'] in ('complete', 'failed') for row in cells), run_id
    assert all((row['exit_code'] == 0) == (row['status'] == 'complete') for row in cells), run_id
    return config['matrix'], {row['candidate']: row for row in cells}


def comparison(triage_id, longscreen_id, root=ROOT):
    matrix, triage = read_block(triage_id, 'triage', root)
    long_matrix, longscreen = read_block(longscreen_id, 'longscreen', root)
    assert matrix == long_matrix, 'Screening blocks use different matrices'
    assert set(triage) == set(matrix['candidates']), 'Triage does not cover the recorded matrix'
    admission = load(resolve_run(longscreen_id, root) / 'configs/admission.json')
    assert admission['triage_run'] == triage_id, 'Longscreen was admitted from a different triage block'
    completed_triage = {name for name, row in triage.items() if row['status'] == 'complete'}
    assert set(longscreen) == completed_triage, 'Longscreen omits or adds candidates'
    assert [(row['candidate'], row['run'], row['triage_status'], row['admitted']) for row in admission['cells']] == [
        (name, row['run'], row['status'], name in completed_triage) for name, row in triage.items()], 'Admission evidence differs'

    rows, incomplete = {}, {}
    request_hashes = {}
    for name, short_cell in triage.items():
        long_cell = longscreen.get(name)
        if long_cell is None or long_cell['status'] != 'complete':
            cell = long_cell or short_cell
            path = resolve_run(cell['run'], root)
            failure_manifest = path / 'manifest.json'
            failure = validate_run(path) if failure_manifest.is_file() else {}
            assert failure.get('status', 'failed') == 'failed', cell['run']
            cleanup = path / 'configs/cleanup.json'
            incomplete[name] = {'stage': 'longscreen' if long_cell else 'triage', 'run': cell['run'],
                                'exit_code': cell['exit_code'], 'error': failure.get('error'),
                                'guard': load(cleanup)['resource_guard'] if cleanup.exists() else []}
            continue
        short, long = (verify(cell['run'], root) for cell in (short_cell, long_cell))
        assert short['stage'] == 'triage' and long['stage'] == 'longscreen', name
        assert profile(short['run'], root) == profile(long['run'], root), f'Placement changed between screens: {name}'
        cases = {**short['cases'], **long['cases']}
        assert set(cases) == set(WORKLOADS), name
        for case, result in cases.items():
            digest = result['request_sha256']
            assert digest == request_hashes.setdefault(case, digest), f'Screening requests differ for {name}/{case}'
        rows[name] = {'triage_run': short['run'], 'longscreen_run': long['run'], 'cases': cases,
                      'min_ram_bytes': min(short['min_ram_bytes'], long['min_ram_bytes']),
                      'peak_gpu_mib': max(short['peak_gpu_mib'], long['peak_gpu_mib']),
                      'sampled_memory_pass': short['sampled_memory_pass'] and long['sampled_memory_pass'],
                      'longscreen_moe_cache': long['moe_cache'], 'longscreen_kv_buffers': long['kv_buffers']}

    reference = matrix['comparators']['latency']
    if reference in rows:
        baseline = rows[reference]['cases']
        for result in rows.values():
            ratios = (result['cases'][case]['seconds'] / baseline[case]['seconds'] for case in WORKLOADS)
            result['relative_latency'] = math.prod(ratios) ** (1 / len(WORKLOADS))
    feasible = [name for name, result in rows.items() if result['sampled_memory_pass']]
    leaders = {case: min(feasible, key=lambda name: rows[name]['cases'][case]['seconds']) for case in WORKLOADS} if feasible else {}
    composite_order = sorted(feasible, key=lambda name: rows[name]['relative_latency']) if reference in rows else []
    return {'triage_block': triage_id, 'longscreen_block': longscreen_id, 'latency_reference': reference, 'matrix': matrix,
            'workload_leaders': leaders, 'composite_order': composite_order, 'measured': rows, 'incomplete': incomplete,
            'scope': 'Exploratory single-pass latency and observed memory. Final capacity, quality and repeated timing are separate.'}


def combine(reports, root=ROOT):
    reference = reports[0]['latency_reference']
    common = reports[0]['measured'][reference]
    reference_recipe = profile(common['longscreen_run'], root)
    baselines, candidates, incomplete = [], {}, {}
    seen = set()
    for report in reports:
        assert report['latency_reference'] == reference, 'Screening reports need the same latency reference'
        baseline = report['measured'][reference]
        assert profile(baseline['longscreen_run'], root) == reference_recipe, 'Reference placement changed between matrices'
        for case in WORKLOADS:
            assert baseline['cases'][case]['request_sha256'] == common['cases'][case]['request_sha256'], f'Reference request changed: {case}'
        block = report['longscreen_block']
        baselines.append({'block': block, 'triage_run': baseline['triage_run'], 'longscreen_run': baseline['longscreen_run'],
                          'seconds': {case: baseline['cases'][case]['seconds'] for case in WORKLOADS},
                          'sampled_memory_pass': baseline['sampled_memory_pass']})
        names = (set(report['measured']) | set(report['incomplete'])) - {reference}
        assert not (seen & names), 'A non-reference candidate occurs in multiple matrices'
        seen.update(names)
        incomplete[block] = report['incomplete']
        for name, result in report['measured'].items():
            if name == reference and name in candidates:
                previous = candidates[name]
                previous['sampled_memory_pass'] &= result['sampled_memory_pass']
                previous['min_ram_bytes'] = min(previous['min_ram_bytes'], result['min_ram_bytes'])
                previous['peak_gpu_mib'] = max(previous['peak_gpu_mib'], result['peak_gpu_mib'])
                continue
            ratios = {case: result['cases'][case]['seconds'] / baseline['cases'][case]['seconds'] for case in WORKLOADS}
            candidates[name] = {**result, 'longscreen_block': block, 'relative_latency_by_workload': ratios}
    feasible = [name for name, result in candidates.items() if result['sampled_memory_pass']]
    leaders = {case: min(feasible, key=lambda name: candidates[name]['relative_latency_by_workload'][case])
               for case in WORKLOADS} if feasible else {}
    return {'latency_reference': reference, 'baselines': baselines, 'measured': candidates, 'incomplete': incomplete,
            'workload_leaders': leaders, 'composite_order': sorted(feasible, key=lambda name: candidates[name]['relative_latency']),
            'scope': 'Single-pass screening comparison using latency ratios to each matrix’s matched reference.'}


def capacity_matrix(reports, combined):
    """Keep the eligible order and prioritize each workload winner for the first boundary block."""
    order = combined['composite_order']
    if not order:
        raise ValueError('No completed screening candidate meets the sampled memory gates')
    reference = combined['latency_reference']
    leaders = combined['workload_leaders']
    priority = list(dict.fromkeys([order[0], *(leaders[case] for case in WORKLOADS)]))
    if reference in order and reference not in priority:
        priority.append(reference)

    base_paths = {report['matrix']['base_profile'] for report in reports}
    assert len(base_paths) == 1, 'Capacity matrix requires a common base-profile file'
    models, recipes = {}, {}
    for report in reports:
        matrix = report['matrix']
        for name, model_path in matrix['model_manifests'].items():
            assert models.setdefault(name, model_path) == model_path, name
        for name, entry in matrix['candidates'].items():
            assert recipes.setdefault(name, entry) == entry, name
    recorded = combined['measured']
    keys = ('triage_run', 'longscreen_run', 'relative_latency', 'relative_latency_by_workload', 'min_ram_bytes', 'peak_gpu_mib')
    return {'base_profile': base_paths.pop(), 'model_manifests': models,
            'comparators': {'latency': reference, 'quality': []},
            'candidates': {name: recipes[name] for name in order},
            'screening_admission': {
                'phase': 'First boundary block; the other memory-eligible recipes remain available',
                'first_candidates': priority, 'eligible_in_composite_order': order, 'workload_leaders': leaders,
                'screen_blocks': [{'triage': report['triage_block'], 'longscreen': report['longscreen_block']} for report in reports],
                'baselines': combined['baselines'],
                'evidence': {name: {key: recorded[name][key] for key in keys} for name in order},
            }}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--triage-block', action='append', required=True)
    parser.add_argument('--longscreen-block', action='append', required=True)
    parser.add_argument('--root', type=pathlib.Path, default=ROOT)
    parser.add_argument('--capacity-matrix-out', type=pathlib.Path, help='Save the verified eligible matrix and first boundary candidates')
    args = parser.parse_args()
    if len(args.triage_block) != len(args.longscreen_block) or any(len(set(values)) != len(values)
            for values in (args.triage_block, args.longscreen_block)):
        parser.error('Provide distinct triage/longscreen block pairs in matching order')
    reports = [comparison(triage, longscreen, args.root) for triage, longscreen in zip(args.triage_block, args.longscreen_block)]
    result = combine(reports, args.root) if len(reports) > 1 else reports[0]
    if args.capacity_matrix_out:
        if len(reports) < 2:
            parser.error('Capacity matrix generation requires both original and supplemental screening blocks')
        if args.capacity_matrix_out.exists():
            parser.error('Choose a new path for the verified capacity matrix')
        save(args.capacity_matrix_out, capacity_matrix(reports, result))
    print(json.dumps(result, ensure_ascii=False, indent=2))
