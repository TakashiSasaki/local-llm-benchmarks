"""Recompute one or more period-006 speed cells from raw streaming records."""
import argparse
import hashlib
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'src'))
from local_llm_benchmarks.study import ROOT, load, resolve_run, sha, validate_run
from local_llm_benchmarks.output_errors import is_output_parser_error
from local_llm_benchmarks.placement64k import fixture_path, native_request, native_result, workload_cases
from verify_placement64k_dispatch import dispatch_evidence

SAMPLER = {'temperature': 0, 'top_k': 0, 'top_p': 1, 'min_p': 0, 'repeat_penalty': 1,
           'seed': 42, 'ignore_eos': True, 'stream': True}
CACHE_ALLOC = re.compile(r'(\w+) MoE cache size =\s*([\d.]+) MiB for ([\d.]+) MiB of host experts, ([\d.]+)% of the misses on the CPU')
CACHE_STATS = re.compile(r'llama_moe_cache: ubatch\s+(<=|>)\s+8: hits = (\d+), misses = (\d+) \((\d+) on the CPU\), hit rate = ([\d.]+)%, uploaded = ([\d.]+) MiB')
CACHE_COPY = re.compile(r'llama_moe_cache: large batches: (\d+) experts copied from the cache, ([\d.]+) MiB')
KV_BUFFER = re.compile(r'llama_kv_cache:\s+(\w+) KV buffer size =\s*([\d.]+) MiB')
KV_TYPES = re.compile(r'llama_kv_cache: size =\s*[\d.]+ MiB \(\s*(\d+) cells,.*\), K \(([^)]+)\):.*V \(([^)]+)\):')


def verify_launch(parent, profile):
    args = load(parent / 'configs/server-command.json')['args']
    expected = [profile['runtime_executable'], '-m', profile['model'], '--host', '127.0.0.1', '--port', '8089',
                '--alias', profile['profile_id'], *profile['server_args']]
    assert args == expected, 'Recorded server command differs from the claimed profile'
    props = load(parent / 'configs/server-props.json')
    assert props['model_alias'] == profile['profile_id']
    assert props['total_slots'] == 1 and props['default_generation_settings']['n_ctx'] == 65536
    assert props['build_info'] == f"{profile['runtime_build']}-{profile['runtime_commit']}"
    return props


def verify_kv_buffers(log, args):
    buffers = KV_BUFFER.findall(log)
    types = KV_TYPES.findall(log)
    if not (buffers or types):
        return None
    assert len(buffers) == len(types), 'KV allocation evidence incomplete'
    entries = [{'device': device, 'mib': float(size), 'cells': int(cells), 'key_type': key, 'value_type': value}
               for (device, size), (cells, key, value) in zip(buffers, types)]
    target = entries[0]
    assert target['cells'] == 65_536
    assert (target['key_type'], target['value_type']) == (args[args.index('-ctk') + 1], args[args.index('-ctv') + 1])
    expected_device = 'CPU' if '--no-kv-offload' in args else args[args.index('--device') + 1]
    assert target['device'] == expected_device, 'KV device differs from the configured placement'
    if args[args.index('--spec-type') + 1] == 'draft-mtp':
        assert len(entries) == 2 and entries[1]['cells'] == 65_536, 'Draft KV allocation missing'
        draft_types = tuple(args[args.index(flag) + 1] for flag in ('--spec-draft-type-k', '--spec-draft-type-v'))
        assert (entries[1]['key_type'], entries[1]['value_type']) == draft_types
    else:
        assert len(entries) == 1, 'Unexpected draft KV allocation'
    return {'target': target, 'draft': entries[1:]}


def moe_cache_evidence(log):
    allocations = [{'device': device, 'mib': float(size), 'host_experts_mib': float(host), 'configured_cpu_share_percent': float(share)}
                   for device, size, host, share in CACHE_ALLOC.findall(log)]
    counts = []
    for op, hit, miss, cpu, hit_rate, uploaded in CACHE_STATS.findall(log):
        hits, misses, cpu_misses = int(hit), int(miss), int(cpu)
        assert hits + misses > 0 and cpu_misses <= misses
        assert abs(float(hit_rate) - 100 * hits / (hits + misses)) <= 0.006
        counts.append({'ubatch': op + '8', 'hits': hits, 'misses': misses, 'misses_on_cpu': cpu_misses,
                       'observed_cpu_miss_percent': 100 * cpu_misses / misses if misses else None,
                       'hit_percent': float(hit_rate), 'uploaded_mib': float(uploaded)})
    copies = [{'expert_copies': int(experts), 'mib': float(size)} for experts, size in CACHE_COPY.findall(log)]
    return {'allocations': allocations, 'shutdown_counters': counts, 'large_batch_copies': copies}


def paging_evidence(memory, windows):
    detailed = [sample for sample in memory if 'windows_counters' in sample]
    results = {}
    for case, start, end in windows:
        counts = [(sample['windows_counters'] or {}).get('pages_input_per_second')
                  for sample in detailed if start <= sample['monotonic'] <= end]
        observed = [count for count in counts if count is not None]
        high = [count is not None and count >= 1024 for count in counts]
        sustained = any(all(high[index:index + 3]) for index in range(len(high) - 2))
        results[case] = {'valid_samples': len(observed), 'missing_samples': len(counts) - len(observed),
                         'peak_pages_per_second': max(observed) if observed else None,
                         'sustained': sustained if observed else None}
    return results


def verify_workload(dataset, rows):
    stage = dataset['stage']
    path = fixture_path(stage)
    fixture = load(path)
    assert dataset['sha256'] == sha(path) and dataset['fixture'] == fixture, 'Fixture provenance differs'
    expected = workload_cases(fixture, stage, dataset['repeat'])
    assert [[row['id'], row['input'], row['output']] for row in rows] == [['warmup', 128, 64], *expected], 'Workload IDs, order or token lengths differ'


def capacity_passed(evidence):
    near = evidence['cases'].get('near_limit')
    native = evidence.get('native_thinking')
    return bool(evidence['stage'] == 'capacity' and near and native and near['quality']['passed'] and native['passed']
                and evidence['sampled_memory_pass'] and evidence['paging_samples'] >= 3
                and evidence['sustained_page_inputs_observed'] is False)


def verify(run_id, root=ROOT):
    parent = resolve_run(run_id, root)
    child = resolve_run(run_id + '-speed', root)
    parent_manifest = validate_run(parent)
    assert parent_manifest['status'] == 'complete', run_id
    manifest = validate_run(child)
    assert manifest['status'] == 'complete' and manifest['benchmark'] == 'placement64k'
    assert manifest['config']['parent_run'] == run_id
    profile = manifest['config']['profile']
    assert parent_manifest['config']['profile'] == profile
    model = load(parent / 'configs/model-file-verification.json')
    assert model['verified'] and model['sha256'] == profile['model_hash'] == parent_manifest['config']['model']['sha256']
    runtime = load(parent / 'configs/runtime-file-verification.json')
    props = verify_launch(parent, profile)
    cleanup = load(parent / 'configs/cleanup.json')
    assert cleanup['server_stopped'] and not cleanup['resource_guard']
    rows = load(child / 'summaries/cases.json')
    summary = load(child / 'summary.json')
    assert rows == summary['cases']
    dataset = load(child / 'configs/workload.json')
    verify_workload(dataset, rows)
    result = {}
    active_windows = []
    for row in rows:
        raw = load(child / 'raw' / (row['id'] + '.json'))
        final = raw['events'][-1]
        request = raw['request']
        assert raw['id'] == row['id'] and raw['repeat'] == dataset['repeat']
        if dataset['stage'] == 'confirmation':
            assert dataset['fixture']['timing_request'] in raw['rendered_with_marker'], 'Confirmation instruction differs'
        assert final['model'] == props['model_alias']
        assert all(request[key] == final['generation_settings'][key] == value for key, value in SAMPLER.items())
        assert request['cache_prompt'] is False and request['return_tokens'] is True
        assert final['timings'] == row['timings'] and final['stop_type'] == row['finish'] == 'limit'
        assert final['stop'] and not final['truncated']
        assert len(request['prompt']) == row['input'] == final['timings']['prompt_n']
        assert request['n_predict'] == row['output'] == final['timings']['predicted_n']
        assert final['timings']['cache_n'] == 0
        output_tokens = [token for event in raw['events'] for token in event.get('tokens', [])]
        assert len(output_tokens) == row['output']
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
            result[row['id']] = {**row, 'prompt_sha256': hashlib.sha256(json.dumps(request['prompt']).encode()).hexdigest(),
                                 'request_sha256': hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest(),
                                 'output_token_sha256': hashlib.sha256(json.dumps(output_tokens).encode()).hexdigest(),
                                 'raw_sha256': sha(child / 'raw' / (row['id'] + '.json'))}
            if 'started_monotonic' in raw:
                active_windows.append((row['id'], raw['started_monotonic'], raw['started_monotonic'] + raw['seconds']))
    native = None
    if dataset.get('native_thinking'):
        assert dataset['stage'] == 'capacity'
        path = child / 'raw/near_limit_thinking.json'
        chat = load(path)
        assert chat['request'] == native_request(props['model_alias'], dataset['fixture'], chat['record_count'])
        assert chat['request']['messages'][0]['content'].strip() in chat['rendered']
        if chat.get('http_status') == 500:
            assert is_output_parser_error(chat)
        else:
            assert chat['response']['model'] == props['model_alias']
        native = native_result(chat, dataset['fixture']['expected'])
        assert native == load(child / 'summaries/native_thinking.json') == summary['native_thinking']
        active_windows.append(('near_limit_thinking', chat['started_monotonic'], chat['started_monotonic'] + chat['seconds']))
        native['raw_sha256'] = sha(path)
    draft = sum(row['timings'].get('draft_n', 0) for row in rows)
    accepted = sum(row['timings'].get('draft_n_accepted', 0) for row in rows)
    assert draft == summary['draft_tokens'] and (draft > 0) == (profile['mtp'] == 'on')
    assert accepted == summary['accepted_draft_tokens'] and 0 <= accepted <= draft
    with (parent / 'logs/memory.jsonl').open(encoding='utf-8') as file:
        samples = [json.loads(line) for line in file if line.strip()]
    minimum = min(row['available_ram_bytes'] for row in samples)
    maximum = max(row['gpu_used_mib'] for row in samples if row['gpu_used_mib'] is not None)
    saved = load(parent / 'summaries/memory.json')
    assert minimum == saved['minimum_available_ram_bytes'] and maximum == saved['peak_gpu_used_mib_system_total']
    paging = paging_evidence(samples, active_windows)
    paging_samples = sum(row['valid_samples'] for row in paging.values())
    sustained = any(row['sustained'] for row in paging.values()) if paging_samples else None
    server_log = (parent / 'logs/llama-server.log').read_text(encoding='utf-8', errors='replace')
    cache = moe_cache_evidence(server_log)
    kv = verify_kv_buffers(server_log, profile['server_args'])
    assert kv is not None or dataset['stage'] == 'screen', 'KV allocation missing'
    dispatch = dispatch_evidence(parent, server_log) if dataset['stage'] == 'dispatch' else None
    return {'run': run_id, 'stage': dataset['stage'], 'cases': result, 'min_ram_bytes': minimum,
            'model_sha256': model['sha256'], 'runtime_sha256': runtime['sha256'], 'fixture_sha256': dataset['sha256'],
            'peak_gpu_mib': maximum, 'samples': len(samples), 'paging_samples': paging_samples, 'paging_by_request': paging,
            'moe_cache': cache, 'kv_buffers': kv, 'shutdown': cleanup.get('shutdown'), 'native_thinking': native,
            'dispatch': dispatch,
            'speculation': {'draft_tokens': draft, 'accepted_draft_tokens': accepted, 'acceptance_rate': accepted / draft if draft else None},
            'sustained_page_inputs_observed': sustained,
            'sampled_memory_pass': minimum >= profile['minimum_available_ram_bytes'] and maximum <= profile['maximum_gpu_used_mib']}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', nargs='+')
    parser.add_argument('--root', type=pathlib.Path, default=ROOT)
    args = parser.parse_args()
    print(json.dumps([verify(run, args.root) for run in args.run], ensure_ascii=False, indent=2))
