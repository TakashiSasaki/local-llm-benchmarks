"""Join 64K triage and longscreen evidence for planning confirmation runs."""
import argparse
import json
import math
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'src'))
from local_llm_benchmarks.study import ROOT, load, resolve_run, validate_run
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
    return {'triage_block': triage_id, 'longscreen_block': longscreen_id, 'latency_reference': reference,
            'workload_leaders': leaders, 'composite_order': composite_order, 'measured': rows, 'incomplete': incomplete,
            'scope': 'Exploratory single-pass latency and observed memory. Final capacity, quality and repeated timing are separate.'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--triage-block', required=True)
    parser.add_argument('--longscreen-block', required=True)
    parser.add_argument('--root', type=pathlib.Path, default=ROOT)
    args = parser.parse_args()
    print(json.dumps(comparison(args.triage_block, args.longscreen_block, args.root), ensure_ascii=False, indent=2))
