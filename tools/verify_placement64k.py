"""Recompute one or more period-006 speed cells from raw streaming records."""
import argparse
import hashlib
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'src'))
from local_llm_benchmarks.study import load, resolve_run, validate_run


def verify(run_id):
    parent = resolve_run(run_id)
    child = resolve_run(run_id + '-speed')
    assert validate_run(parent)['status'] == 'complete', run_id
    manifest = validate_run(child)
    assert manifest['status'] == 'complete' and manifest['benchmark'] == 'placement64k'
    profile = manifest['config']['profile']
    props = load(parent / 'configs/server-props.json')
    assert props['total_slots'] == 1 and props['default_generation_settings']['n_ctx'] == 65536
    cleanup = load(parent / 'configs/cleanup.json')
    assert cleanup['server_stopped'] and not cleanup['resource_guard']
    rows = load(child / 'summaries/cases.json')
    summary = load(child / 'summary.json')
    assert rows == summary['cases']
    dataset = load(child / 'configs/workload.json')
    assert len(rows) == {'screen': 6, 'triage': 3, 'capacity': 2, 'confirmation': 5}[dataset['stage']]
    assert len(set(row['id'] for row in rows)) == len(rows)
    result = {}
    active_windows = []
    for row in rows:
        raw = load(child / 'raw' / (row['id'] + '.json'))
        final = raw['events'][-1]
        request = raw['request']
        assert final['timings'] == row['timings'] and final['stop_type'] == row['finish'] == 'limit'
        assert final['stop'] and not final['truncated']
        assert len(request['prompt']) == row['input'] == final['timings']['prompt_n']
        assert request['n_predict'] == row['output'] == final['timings']['predicted_n']
        assert row['input'] + row['output'] < 65536
        assert 0 < raw['ttft'] == row['ttft'] <= raw['seconds'] == row['seconds']
        if row['id'] == 'near_limit':
            content = ''.join(event.get('content', '') for event in raw['events'])
            match = re.search(r'\{[^{}]*\}', content)
            try:
                actual = json.loads(match[0]) if match else {}
            except ValueError:
                actual = {}
            expected = dataset['fixture']['expected']
            assert row['quality'] == {'actual': actual, 'expected': expected, 'passed': actual == expected}
        if row['id'] != 'warmup':
            result[row['id']] = {**row, 'prompt_sha256': hashlib.sha256(json.dumps(request['prompt']).encode()).hexdigest()}
            if 'started_monotonic' in raw:
                active_windows.append((raw['started_monotonic'], raw['started_monotonic'] + raw['seconds']))
    draft = sum(row['timings'].get('draft_n', 0) for row in rows)
    assert draft == summary['draft_tokens'] and (draft > 0) == (profile['mtp'] == 'on')
    with (parent / 'logs/memory.jsonl').open(encoding='utf-8') as file:
        samples = [json.loads(line) for line in file if line.strip()]
    minimum = min(row['available_ram_bytes'] for row in samples)
    maximum = max(row['gpu_used_mib'] for row in samples if row['gpu_used_mib'] is not None)
    saved = load(parent / 'summaries/memory.json')
    assert minimum == saved['minimum_available_ram_bytes'] and maximum == saved['peak_gpu_used_mib_system_total']
    counters = [sample['windows_counters'] for sample in samples
                if sample.get('windows_counters') and any(start <= sample['monotonic'] <= end for start, end in active_windows)]
    high = [item['pages_input_per_second'] >= 1024 for item in counters if item['pages_input_per_second'] is not None]
    sustained = any(all(high[index:index + 3]) for index in range(len(high) - 2))
    return {'run': run_id, 'stage': dataset['stage'], 'cases': result, 'min_ram_bytes': minimum,
            'peak_gpu_mib': maximum, 'samples': len(samples), 'paging_samples': len(high),
            'sustained_page_inputs_observed': sustained if high else None,
            'sampled_memory_pass': minimum >= profile['minimum_available_ram_bytes'] and maximum <= profile['maximum_gpu_used_mib']}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', nargs='+')
    print(json.dumps([verify(run) for run in parser.parse_args().run], ensure_ascii=False, indent=2))
