"""Serial placement blocks with deterministic ordering and durable cell states."""
import argparse
import gzip
import json
import pathlib
import random
import re
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'src'))
from local_llm_benchmarks.study import ROOT, create_run, load, now, resolve_run, save, sha, snapshot_sources, validate_run

MATRIX = ROOT / 'experiments/period-006/configs/placement-matrix-v1.json'


def preflight_quality():
    """Check the checkout and scorer before spending a model load on a quality cell."""
    from local_llm_benchmarks.bfcl import components
    from local_llm_benchmarks.humaneval_standard_windows import grade, provenance

    dataset = ROOT / 'datasets/humaneval/b9453e8'
    legacy_adapter = ROOT / 'artifacts/local-llm/hermes/benchmarks/compare_models.py'
    if not legacy_adapter.is_file():
        raise FileNotFoundError(legacy_adapter)
    for name, digest in load(dataset / 'manifest.json')['files'].items():
        assert sha(dataset / name) == digest, name
    with gzip.open(dataset / 'HumanEval.jsonl.gz', 'rt', encoding='utf-8') as source:
        sample = json.loads(next(source))
    canonical = grade(sample['prompt'] + sample['canonical_solution'], sample)
    assert canonical['passed'], canonical
    problems, _, _ = components()
    assert len(problems) == 80
    return {'bfcl_pinned_controls': len(problems), 'humaneval_canonical': sample['task_id'],
            'humaneval_policy': provenance(), 'legacy_adapter_sha256': sha(legacy_adapter)}


def recipe(matrix, name):
    entry = matrix['candidates'][name]
    profile = load(ROOT / matrix['base_profile'])
    args = profile['server_args']
    for flag, value in {**entry.get('args', {}), '--n-cpu-moe': str(entry.get('cpu_moe', 29))}.items():
        if flag in args:
            args[args.index(flag) + 1] = value
        else:
            args.extend([flag, value])
    args.extend(entry.get('flags', []))
    args.extend(['-lv', '4'])
    profile.update(continuous_gpu_guard=True, detailed_memory=True, humaneval_grader_policy='standard-windows-v1')
    return profile, matrix['model_manifests'][entry.get('model', 'iq3m')], entry.get('mtp', 'off'), entry.get('load_mode', 'mmap'), entry.get('cpu_moe', 29)


def admit_longscreen(block, matrix):
    """Keep every valid triage completion so a short-latency rank cannot prune a long winner."""
    sys.path.insert(0, str(ROOT / 'tools'))
    from verify_placement64k import verify

    path = resolve_run(block)
    manifest = validate_run(path)
    assert manifest['status'] == 'complete' and manifest['config']['stage'] == 'triage', block
    assert manifest['config']['matrix'] == matrix, 'Long screening must use the measured matrix'
    admission = []
    for cell in load(path / 'summary.json')['cells']:
        row = {'candidate': cell['candidate'], 'run': cell['run'], 'triage_status': cell['status']}
        if cell['status'] == 'complete':
            evidence = verify(cell['run'])
            assert evidence['stage'] == 'triage'
            row.update(admitted=True, sampled_memory_pass=evidence['sampled_memory_pass'])
        else:
            row.update(admitted=False, reason='Triage did not complete')
        admission.append(row)
    assert len({row['candidate'] for row in admission}) == len(admission), 'Expected one triage cell per candidate'
    return admission


def admit_quality_reference(block, matrix):
    """Choose the first planned F16 control that finished the long workload within the memory gate."""
    sys.path.insert(0, str(ROOT / 'tools'))
    from verify_placement64k import verify

    path = resolve_run(block)
    manifest = validate_run(path)
    assert manifest['status'] == 'complete' and manifest['config']['stage'] == 'longscreen', block
    assert manifest['config']['matrix'] == matrix, 'Quality reference must use the measured matrix'
    cells = {cell['candidate']: cell for cell in load(path / 'summary.json')['cells']}
    choices = []
    for name in matrix['comparators']['quality']:
        cell = cells.get(name)
        row = {'candidate': name, 'longscreen_run': cell['run'] if cell else None,
               'status': cell['status'] if cell else 'not-admitted-to-longscreen', 'sampled_memory_pass': False}
        if cell and cell['status'] == 'complete':
            evidence = verify(cell['run'])
            assert evidence['stage'] == 'longscreen'
            row.update(sampled_memory_pass=evidence['sampled_memory_pass'], min_ram_bytes=evidence['min_ram_bytes'],
                       peak_gpu_mib=evidence['peak_gpu_mib'])
        choices.append(row)
    selected = next((row['candidate'] for row in choices if row['sampled_memory_pass']), None)
    return {'longscreen_block': block, 'selected': selected, 'candidates': choices}


def admit_quality_candidates(block, matrix):
    sys.path.insert(0, str(ROOT / 'tools'))
    from verify_placement64k import capacity_passed, verify

    path = resolve_run(block)
    manifest = validate_run(path)
    assert manifest['status'] == 'complete' and manifest['config']['stage'] == 'capacity', block
    assert manifest['config']['matrix'] == matrix, 'Quality candidates must use the boundary matrix'
    admission = []
    for cell in load(path / 'summary.json')['cells']:
        row = {'candidate': cell['candidate'], 'capacity_run': cell['run'], 'capacity_status': cell['status'], 'admitted': False}
        if cell['status'] == 'complete':
            evidence = verify(cell['run'])
            row.update(admitted=capacity_passed(evidence), sampled_memory_pass=evidence['sampled_memory_pass'],
                       paging_samples=evidence['paging_samples'], sustained_page_inputs=evidence['sustained_page_inputs_observed'],
                       fixed_retrieval_passed=evidence['cases']['near_limit']['quality']['passed'],
                       native_thinking_passed=bool(evidence.get('native_thinking') and evidence['native_thinking']['passed']))
        admission.append(row)
    assert len({row['candidate'] for row in admission}) == len(admission), 'Expected one boundary cell per candidate'
    return {'capacity_block': block, 'cells': admission}


def admit_confirmation(block, control_block, matrix):
    sys.path.insert(0, str(ROOT / 'tools'))
    from rank_placement64k import compare_quality, profile, quality

    path = resolve_run(block)
    manifest = validate_run(path)
    assert manifest['status'] == 'complete' and manifest['config']['stage'] == 'quality', block
    assert manifest['config']['matrix'] == matrix, 'Confirmation must use the quality-tested matrix'
    control_path = resolve_run(control_block)
    control_manifest = validate_run(control_path)
    assert control_manifest['status'] == 'complete' and control_manifest['config']['stage'] == 'quality', control_block
    control_cells = load(control_path / 'summary.json')['cells']
    control = quality(control_cells)
    boundary = load(path / 'configs/quality-candidate-admission.json')
    capacities = {row['candidate']: row['capacity_run'] for row in boundary['cells'] if row['admitted']}
    cells = load(path / 'summary.json')['cells']
    assert list(capacities) == [cell['candidate'] for cell in cells], 'Quality order differs from capacity admission'

    rows = []
    for cell in cells:
        name = cell['candidate']
        capacity_run = capacities[name]
        row = {'candidate': name, 'capacity_run': capacity_run, 'quality_run': cell['run'], 'admitted': False}
        try:
            scores = quality([cell], profile(capacity_run))
            row.update(quality=compare_quality(scores, control), admitted=True)
        except (AssertionError, KeyError, OSError, ValueError) as error:
            row['reason'] = str(error) or type(error).__name__
        rows.append(row)
    qualified = [row['candidate'] for row in rows if row['admitted']]
    reference = matrix['comparators']['latency']
    if qualified and reference not in matrix['candidates']:
        reference = qualified[0]
    names = list(dict.fromkeys([reference, *qualified])) if qualified else []
    return {'quality_block': block, 'control_block': control_block, 'quality_reference': control_cells[0]['candidate'],
            'capacity_block': boundary['capacity_block'], 'latency_reference': reference,
            'timing_only_reference': bool(qualified) and reference not in qualified, 'cells': rows, 'candidates': names}


def run(block, stage, names, repeats, triage_block=None, quality_reference_from=None, matrix_path=MATRIX,
        quality_from_capacity=None, confirmation_from_quality=None):
    matrix = load(ROOT / matrix_path)
    if triage_block and (stage != 'longscreen' or names is not None or repeats != 1):
        raise ValueError('A triage-derived longscreen uses its own candidate list and one pass')
    if quality_reference_from or quality_from_capacity:
        if stage != 'quality' or names is not None or repeats != 1 or (quality_reference_from and quality_from_capacity):
            raise ValueError('Automatic quality selection requires one quality pass and one source block')
    if confirmation_from_quality and (stage != 'confirmation' or names is not None):
        raise ValueError('Quality-derived confirmation uses its own candidate list')
    admission = admit_longscreen(triage_block, matrix) if triage_block else None
    reference = admit_quality_reference(quality_reference_from, matrix) if quality_reference_from else None
    qualification = admit_quality_candidates(quality_from_capacity, matrix) if quality_from_capacity else None
    confirmation = admit_confirmation(*confirmation_from_quality, matrix) if confirmation_from_quality else None
    if admission is not None:
        names = [row['candidate'] for row in admission if row['admitted']]
    elif reference is not None:
        print(json.dumps({'event': 'quality_reference_selection', **reference}), flush=True)
        if reference['selected'] is None:
            raise ValueError('Neither planned F16 quality reference passed the longscreen memory gate')
        names = [reference['selected']]
    elif qualification is not None:
        print(json.dumps({'event': 'quality_candidate_admission', **qualification}), flush=True)
        names = [row['candidate'] for row in qualification['cells'] if row['admitted']]
        if not names:
            raise ValueError('No candidate passed fixed retrieval, native thinking, and the boundary resource checks')
    elif confirmation is not None:
        print(json.dumps({'event': 'confirmation_candidate_admission', **confirmation}), flush=True)
        names = confirmation['candidates']
        if not names:
            raise ValueError('No candidate satisfied the F16-referenced quality margins')
    elif names is None:
        names = list(matrix['candidates'])
    if not names or len(set(names)) != len(names) or any(name not in matrix['candidates'] for name in names):
        raise ValueError('Select unique candidates from the matrix')
    if repeats < 1 or not re.fullmatch(r'[a-z0-9-]+', block):
        raise ValueError('Use a unique lowercase block ID and a positive repeat count')
    quality_preflight = preflight_quality() if stage == 'quality' else None
    queue_id = f'period-006-placement-{stage}-{block}'
    order = []
    for rep in range(repeats):
        ordered = names[:]
        if stage == 'confirmation':
            random.Random(65536 + rep).shuffle(ordered)
        order.extend({'candidate': name, 'repeat': rep, 'run': f'{queue_id}-{name}-r{rep + 1}', 'status': 'queued'} for name in ordered)
    path = create_run('Qwen 64K placement ' + stage, 'placement64k-block', run_id=queue_id,
                      period='period-006', config={'matrix': matrix, 'stage': stage, 'order': order})
    if admission is not None:
        save(path / 'configs/admission.json', {'triage_run': triage_block, 'cells': admission})
    if quality_preflight:
        save(path / 'configs/quality-preflight.json', quality_preflight)
    if reference is not None:
        save(path / 'configs/quality-reference-selection.json', reference)
    if qualification is not None:
        save(path / 'configs/quality-candidate-admission.json', qualification)
    if confirmation is not None:
        save(path / 'configs/confirmation-admission.json', confirmation)
    snapshot_sources(path)
    manifest = load(path / 'manifest.json')
    manifest.update(status='running', started_at=now())
    save(path / 'manifest.json', manifest)
    progress = path / 'summaries/progress.json'
    save(progress, order)
    try:
        for cell in order:
            profile, metadata, mtp, mode, cpu = recipe(matrix, cell['candidate'])
            if stage == 'quality':
                profile['benchmark_extra_args'] = [*profile.get('benchmark_extra_args', []), '--continue-on-output-parser-error']
            config = path / 'configs' / (cell['candidate'] + '.json')
            save(config, profile)
            argv = [sys.executable, '-B', '-X', 'utf8', str(ROOT / 'scripts/run_mtp_study.py'), '--period', 'period-006',
                    '--id', cell['run'], '--model-manifest', metadata, '--profile', str(config.relative_to(ROOT)),
                    '--cpu-moe', str(cpu), '--load-mode', mode, '--mtp', mtp]
            argv.extend(['--quality-only'] if stage == 'quality' else ['--speed-only', '--placement', stage, '--repeat', str(cell['repeat'])])
            with (path / 'logs' / (cell['run'] + '.log')).open('w', encoding='utf-8') as log:
                process = subprocess.Popen(argv, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
                cell.update(status='running', pid=process.pid, started_at=now())
                save(progress, order)
                print(json.dumps(cell), flush=True)
                try:
                    code = process.wait()
                except BaseException:
                    process.wait()
                    raise
            cell.update(status='complete' if code == 0 else 'failed', exit_code=code, ended_at=now())
            save(progress, order)
            print(json.dumps(cell), flush=True)
        save(path / 'summary.json', {'outcome': 'passed' if all(c['status'] == 'complete' for c in order) else 'partial',
                                    'child_runs': [c['run'] for c in order], 'cells': order})
        manifest.update(status='complete', completed_at=now())
    except BaseException as exc:
        manifest.update(status='failed', error=repr(exc))
        raise
    finally:
        save(path / 'manifest.json', manifest)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--block', required=True)
    parser.add_argument('--stage', choices=['triage', 'longscreen', 'capacity', 'screen', 'confirmation', 'quality', 'dispatch'], required=True)
    parser.add_argument('--candidate', action='append')
    parser.add_argument('--repeats', type=int, default=1)
    parser.add_argument('--matrix', type=pathlib.Path, default=MATRIX, help='Placement matrix JSON relative to the repository or absolute')
    parser.add_argument('--triage-block', help='Extend every verified completion of this finished triage block to the longscreen')
    quality_source = parser.add_mutually_exclusive_group()
    quality_source.add_argument('--quality-reference-from', help='Select the planned F16 reference using this completed longscreen block')
    quality_source.add_argument('--quality-from-capacity', help='Run the quality tests for verified passes in this completed capacity block')
    parser.add_argument('--confirmation-from-quality', nargs=2, metavar=('CANDIDATES', 'F16_CONTROL'),
                        help='Run matched confirmation rounds after auditing two completed quality blocks')
    args = parser.parse_args()
    run(args.block, args.stage, args.candidate, args.repeats, args.triage_block, args.quality_reference_from, args.matrix,
        args.quality_from_capacity, args.confirmation_from_quality)
