"""Build dated CSV indexes from saved manifests. No grading or inference."""

import collections
import csv
import hashlib
import json
from pathlib import Path


OUTPUT = Path(__file__).resolve().parent
ROOT = OUTPUT.parents[1]
RUN_FIELDS = (
    'period', 'run_id', 'benchmark', 'experiment_type', 'harness', 'kind',
    'status', 'outcome', 'title', 'model', 'quantization', 'runtime_build',
    'context_tokens', 'output_limit_config', 'thinking', 'mtp', 'gpu_layers',
    'cpu_moe_layers', 'placement', 'kv', 'dataset', 'model_sha256',
    'parent_run', 'source_run', 'created_at', 'completed_at', 'expected',
    'attempted', 'planned_cases', 'samples', 'passed', 'failed', 'excluded',
    'unscored_cases', 'output_cap_hits', 'median_seconds', 'total_seconds',
    'median_request_seconds', 'median_decode_tokens_per_second',
    'aggregate_decode_tokens_per_second', 'draft_tokens', 'accepted_draft_tokens',
    'humaneval_base', 'humaneval_plus', 'generation_metrics', 'memory',
    'resources', 'scope', 'manifest', 'summary', 'detail_directory',
    'source_manifest', 'rendered_report', 'manifest_sha256', 'summary_sha256',
)


def load(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cell(value):
    if isinstance(value, (dict, list, bool)):
        return json.dumps(value, ensure_ascii=False, separators=(',', ':'))
    if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')):
        return "'" + value
    return value


def write_csv(name, fields, rows):
    with (OUTPUT / name).open('w', newline='', encoding='utf-8-sig') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: cell(row.get(key)) for key in fields})


def pick(*values):
    return next((value for value in values if value is not None), None)


def mapping(value):
    return value if isinstance(value, dict) else {}


def relative(path):
    return path.relative_to(ROOT).as_posix() if path.exists() else None


def server_arg(profile, flag):
    args = profile.get('server_args')
    if isinstance(args, list) and flag in args[:-1]:
        return args[args.index(flag) + 1]
    return None


def run_index():
    closed = {}
    for period, file in [('period-001', 'runs.json'), ('period-002', 'closure.json')]:
        records = load(ROOT / 'experiments' / period / file)['runs']
        for record in records:
            closed[record['run_id']] = (period, record['manifest_sha256'])

    rows = []
    for path in sorted((ROOT / 'runs').glob('*/manifest.json')):
        manifest = load(path)
        run_id = manifest['run_id']
        assert run_id == path.parent.name
        frozen = closed.get(run_id)
        period = frozen[0] if frozen else manifest.get('period', 'unassigned')
        manifest_sha = sha256(path)
        if frozen and manifest_sha != frozen[1]:
            raise ValueError(f'Closed manifest changed: {run_id}')
        summary_path = path.with_name('summary.json')
        summary = load(summary_path) if summary_path.exists() else {}
        config = mapping(manifest.get('config'))
        profile = mapping(config.get('profile'))
        model = mapping(config.get('model'))
        row = {key: pick(summary.get(key), manifest.get(key), config.get(key)) for key in RUN_FIELDS}
        row.update(
            period=period, run_id=run_id, benchmark=manifest.get('benchmark'),
            status=manifest.get('status'), kind=manifest.get('kind'),
            experiment_type=manifest.get('experiment_type'), harness=manifest.get('harness'),
            model=pick(model.get('model'), model.get('id'), config.get('model'), summary.get('model'), manifest.get('models')),
            quantization=pick(model.get('quantization'), config.get('quantization'), summary.get('quantization')),
            model_sha256=pick(model.get('sha256'), config.get('model_sha256'), profile.get('model_hash')),
            runtime_build=pick(config.get('runtime_build'), profile.get('runtime_build')),
            context_tokens=pick(config.get('context'), config.get('context_tokens'), profile.get('context_tokens')),
            output_limit_config=pick(config.get('max_output'), config.get('max_output_tokens'),
                                     config.get('generation_max_tokens'), config.get('max_tokens_per_response')),
            gpu_layers=pick(config.get('n_gpu_layers'), config.get('gpu_layers'), server_arg(profile, '-ngl')),
            cpu_moe_layers=pick(config.get('cpu_moe_layers'), summary.get('cpu_moe_layers'),
                                server_arg(profile, '--n-cpu-moe')),
            placement=pick(config.get('placement'), config.get('gpu_placement'), profile.get('placement_note')),
            manifest=relative(path), summary=relative(summary_path), detail_directory=relative(path.parent),
            source_manifest=relative(path.with_name('source-manifest.json')),
            rendered_report=relative(ROOT / 'reports' / run_id / 'index.html'),
            manifest_sha256=manifest_sha,
            summary_sha256=sha256(summary_path) if summary_path.exists() else None,
        )
        rows.append(row)

    ids = {row['run_id'] for row in rows}
    assert len(rows) == len(ids) and closed.keys() <= ids
    rows.sort(key=lambda row: (row['period'], row['created_at'] or '', row['run_id']))
    write_csv('runs.csv', RUN_FIELDS, rows)
    for period in sorted({row['period'] for row in rows}):
        members = [row for row in rows if row['period'] == period]
        print(period, len(members), dict(collections.Counter(row['status'] for row in members)),
              dict(collections.Counter(row['kind'] for row in members)),
              'summaries', sum(row['summary'] is not None for row in members))


def condition_indexes():
    first = 'experiments/period-001/comparison.json'
    rows = []
    for model in load(ROOT / first)['rows']:
        for name, record in model['conditions'].items():
            rows.append({**record, 'condition': name, 'row_id': model['id'],
                         'model': model['model'], 'quantization': model['quantization'],
                         'placement': model['placement'], 'mode_control': model['mode_control'],
                         'memory': model['memory'], 'source': first})
    write_csv('period-001-conditions.csv', (
        'row_id', 'model', 'quantization', 'condition', 'placement', 'mode_control',
        'status', 'saved', 'expected', 'passed_saved', 'score', 'seconds_saved',
        'benchmark_decode_tok_s', 'decode_statistics_cases', 'unknown_statistics',
        'caps_known', 'parser_errors', 'empty_final_known', 'memory', 'evidence', 'error', 'source',
    ), rows)
    second = 'experiments/period-002/reports/completed.json'
    rows = [{**record, 'source': second} for record in load(ROOT / second)['conditions']]
    write_csv('period-002-conditions.csv', (
        'model', 'suite', 'thinking', 'collection', 'saved', 'expected', 'passed_saved',
        'capped_no_final_aware_passed', 'median_api_seconds', 'total_api_seconds',
        'aggregate_decode_tps', 'completion_tokens', 'output_caps', 'empty_final_cases',
        'categories', 'timeout_cohorts', 'source_runs', 'source',
    ), rows)


if __name__ == '__main__':
    run_index()
    condition_indexes()
