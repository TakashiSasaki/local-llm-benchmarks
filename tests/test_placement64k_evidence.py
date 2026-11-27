"""Reject mismatched workload or quality requests before ranking 64K candidates."""
import json
import pathlib
import struct
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'scripts'))
import rank_placement64k as ranking
import run_placement64k as runner
import verify_placement64k as verifier
from verify_placement64k_dispatch import routed_experts, scheduler_nodes
import compare_placement64k_screen as screening
from local_llm_benchmarks.placement64k import CONFIRMATION_FIXTURE, FIXTURE, native_request, native_result
from verify_placement64k import load, sha, verify_workload


class PlacementEvidence(unittest.TestCase):
    def test_fixture_identity_and_case_lengths_are_required(self):
        dataset = {'stage': 'triage', 'fixture': load(FIXTURE), 'sha256': sha(FIXTURE), 'repeat': 0}
        rows = [{'id': 'warmup', 'input': 128, 'output': 64},
                {'id': 'short', 'input': 4096, 'output': 256},
                {'id': 'long_generation', 'input': 128, 'output': 2048}]
        verify_workload(dataset, rows)
        with self.assertRaisesRegex(AssertionError, 'Fixture provenance'):
            verify_workload(dict(dataset, sha256='other'), rows)
        with self.assertRaisesRegex(AssertionError, 'Workload IDs'):
            verify_workload(dataset, rows[:2] + [dict(rows[-1], output=1024)])

    def test_confirmation_requires_independent_fixture_and_seeded_order(self):
        fixture = load(CONFIRMATION_FIXTURE)
        exploration = load(FIXTURE)
        self.assertEqual(fixture['timing'], exploration['timing'])
        self.assertNotEqual(fixture['timing_request'], exploration['timing_request'])
        self.assertNotIn(exploration['record'], fixture['records'])
        dataset = {'stage': 'confirmation', 'fixture': fixture, 'sha256': sha(CONFIRMATION_FIXTURE), 'repeat': 0}
        counts = {key: (prompt, output) for key, prompt, output in fixture['timing']}
        counts['warmup'] = (128, 64)
        order = ('warmup', 'medium', 'short', 'long', 'long_generation')
        rows = [{'id': key, 'input': counts[key][0], 'output': counts[key][1]} for key in order]
        verify_workload(dataset, rows)
        with self.assertRaisesRegex(AssertionError, 'Fixture provenance'):
            verify_workload(dict(dataset, fixture=exploration, sha256=sha(FIXTURE)), rows)
        with self.assertRaisesRegex(AssertionError, 'Workload IDs'):
            verify_workload(dataset, rows[:-2] + rows[-2:][::-1])

    def test_cache_allocation_and_cpu_misses_are_distinct_evidence(self):
        startup = 'I impl: CUDA0 MoE cache size = 254.20 MiB for 10428.00 MiB of host experts, 50% of the misses on the CPU'
        shutdown = 'I llama_moe_cache: ubatch  > 8: hits = 8, misses = 12 (6 on the CPU), hit rate = 40.00%, uploaded = 9.25 MiB'
        self.assertEqual(verifier.moe_cache_evidence(startup)['shutdown_counters'], [])
        copies = 'I llama_moe_cache: large batches: 330849 experts copied from the cache, 154516.83 MiB'
        result = verifier.moe_cache_evidence('\n'.join((startup, shutdown, copies)))
        self.assertEqual(result['allocations'][0]['mib'], 254.2)
        self.assertEqual(result['allocations'][0]['configured_cpu_share_percent'], 50)
        self.assertEqual(result['shutdown_counters'][0]['misses_on_cpu'], 6)
        self.assertEqual(result['shutdown_counters'][0]['observed_cpu_miss_percent'], 50)
        self.assertEqual(result['large_batch_copies'], [{'expert_copies': 330849, 'mib': 154516.83}])
        with self.assertRaises(AssertionError):
            verifier.moe_cache_evidence(shutdown.replace('(6 on', '(13 on'))

    def test_dispatch_extracts_scheduler_and_mct1_routing_evidence(self):
        log = ('D node # 42 (MUL_MAT_ID):        ffn_moe_up-0 ( 512K) [  CPU weight] use=1,c=1: [inputs]\n'
               'D node # 43 (      ADD):        ffn_moe_out-0 (   1M) [CUDA0   best] use=1,c=1: [inputs]\n'
               'D node # 44 (  RESHAPE):       ffn_moe_view-0 (   1M) [CUDA0   best] use=1,c=0: [inputs]')
        self.assertEqual(scheduler_nodes(log)['CPU']['MUL_MAT_ID']['example_nodes'], ['ffn_moe_up-0'])
        self.assertEqual(list(scheduler_nodes(log)['CUDA0']), ['ADD'])
        header = b'MCT1' + struct.pack('<3I', 40, 2, 1)
        group = struct.pack('<4I2d3QIQ', 0, 256, 1, 8, 1.0, 1.0, 4096, 4096, 256, 1, 4096)
        records = struct.pack('<7i', 8, 2, 4, 9, 201, 9, 4)
        actual = routed_experts(header + group + records)
        self.assertEqual(actual['lookups'], 1)
        self.assertEqual(actual['layers'][8]['most_selected'], [(9, 2), (201, 1), (4, 1)])
        with self.assertRaises(struct.error):
            routed_experts(header + group + records[:-1])

    def test_target_and_draft_kv_are_checked_against_their_own_types(self):
        log = ('I llama_kv_cache: CUDA0 KV buffer size = 520.00 MiB\n'
               'I llama_kv_cache: size = 520.00 MiB ( 65536 cells, 10 layers, 1/1 seqs), K (q8_0): 340.00 MiB, V (q4_0): 180.00 MiB\n'
               'I llama_kv_cache: CUDA0 KV buffer size = 128.00 MiB\n'
               'I llama_kv_cache: size = 128.00 MiB ( 65536 cells, 1 layers, 1/1 seqs), K (f16): 64.00 MiB, V (f16): 64.00 MiB')
        args = ['--device', 'CUDA0', '-ctk', 'q8_0', '-ctv', 'q4_0', '--spec-type', 'draft-mtp',
                '--spec-draft-type-k', 'f16', '--spec-draft-type-v', 'f16']
        result = verifier.verify_kv_buffers(log, args)
        self.assertEqual(result['target']['value_type'], 'q4_0')
        self.assertEqual(result['draft'][0]['value_type'], 'f16')
        with self.assertRaisesRegex(AssertionError, 'KV device differs'):
            verifier.verify_kv_buffers(log, args + ['--no-kv-offload'])
        with self.assertRaisesRegex(AssertionError, 'Draft KV allocation missing'):
            verifier.verify_kv_buffers('\n'.join(log.splitlines()[:2]), args)

    def test_paging_streak_cannot_bridge_requests_or_missing_samples(self):
        counters = {1: 2048, 2: 2048, 3: 2048, 4: None, 5: 2048, 6: 2048, 7: 2048}
        log = [{'monotonic': time, 'windows_counters': {'pages_input_per_second': rate} if rate else None}
               for time, rate in counters.items()]
        result = verifier.paging_evidence(log, [('first', 1, 2), ('second', 3, 6), ('third', 7, 7)])
        self.assertEqual([row['valid_samples'] for row in result.values()], [2, 3, 1])
        self.assertEqual(result['second']['missing_samples'], 1)
        self.assertFalse(any(row['sustained'] for row in result.values()))
        self.assertTrue(verifier.paging_evidence(log, [('single', 5, 7)])['single']['sustained'])

    def test_native_capacity_requires_reasoning_final_json_and_shared_budget(self):
        fixture = load(FIXTURE)
        request = native_request('qwen', fixture, 2)
        text = request['messages'][0]['content']
        self.assertLess(text.index(fixture['expected']['start']), text.index(fixture['expected']['middle']))
        self.assertLess(text.index(fixture['expected']['middle']), text.index(fixture['expected']['end']))
        self.assertTrue(request['chat_template_kwargs']['enable_thinking'])
        self.assertEqual(request['reasoning_budget_tokens'], 256)
        self.assertEqual(request['max_tokens'], 768)

        choice = {'finish_reason': 'stop', 'message': {'reasoning_content': 'Verified the three markers.',
                                                       'content': json.dumps(fixture['expected'])}}
        usage = {'prompt_tokens': 64_500, 'completion_tokens': 512, 'total_tokens': 65_012,
                 'prompt_tokens_details': {'cached_tokens': 0}}
        raw = {'response': {'choices': [choice], 'usage': usage}, 'prompt_token_ids': [0] * 64_500, 'seconds': 1.0}
        self.assertTrue(native_result(raw, fixture['expected'])['passed'])
        with mock.patch.dict(usage, total_tokens=65_537):
            self.assertFalse(native_result(raw, fixture['expected'])['passed'])
        with mock.patch.dict(choice, finish_reason='length'):
            self.assertFalse(native_result(raw, fixture['expected'])['passed'])
        with mock.patch.dict(choice['message'], reasoning_content=' ', content=json.dumps(fixture['expected'])):
            self.assertFalse(native_result(raw, fixture['expected'])['passed'])
        with mock.patch.dict(choice['message'], content='{}'):
            self.assertFalse(native_result(raw, fixture['expected'])['passed'])

    def test_different_quality_requests_cannot_qualify_faster_candidate(self):
        def confirmation(cells):
            name = cells[0]['candidate']
            cases = {case: {'seconds': 10 if name == 'base' else 8, 'ttft': 4,
                            'request_sha256': case, 'timings': {'prompt_per_second': 80, 'predicted_per_second': 30}}
                     for case in ranking.WORKLOADS}
            return [(n, {'cases': cases, 'run': name + str(n), 'min_ram_bytes': 2**32, 'peak_gpu_mib': 7000})
                    for n in range(5)], (name,)

        def quality(cells, recipe=None):
            label = cells[0]['candidate']
            return {('bfcl', 'on'): {'passed': 70, 'requests': {'case': 'changed' if label == 'fast' else 'same'}}}

        candidates = {name: [{'candidate': name, 'status': 'complete', 'run': name}] for name in ('base', 'fast', 'control')}
        with mock.patch.object(ranking, 'confirmation', side_effect=confirmation), \
             mock.patch.object(ranking, 'profile', side_effect=lambda run: (run,)), \
             mock.patch.object(ranking, 'quality', side_effect=quality), \
             mock.patch.object(ranking, 'verify', return_value={'cases': {'near_limit': {'quality': {'passed': True}}},
                                                               'stage': 'capacity', 'sampled_memory_pass': True, 'native_thinking': {'passed': True},
                                                               'paging_samples': 6, 'sustained_page_inputs_observed': False}):
            result = ranking.rank({key: candidates[key] for key in ('base', 'fast')}, candidates, candidates, 'base', 'control')

        self.assertEqual(result['recommendation']['candidate'], 'base')
        self.assertIn('quality requests differ', result['excluded']['fast'])
        self.assertEqual(result['workload_fastest']['long'], {'candidate': 'base', 'median_seconds': 10})
        self.assertEqual(result['ranking'][0]['medians']['short']['seconds_by_repeat'], dict.fromkeys(range(5), 10))

    def test_long_screen_carries_slower_short_cells_to_the_long_comparison(self):
        dataset = {'stage': 'longscreen', 'fixture': load(FIXTURE), 'sha256': sha(FIXTURE), 'repeat': 0}
        rows = [{'id': 'warmup', 'input': 128, 'output': 64},
                {'id': 'medium', 'input': 32768, 'output': 256},
                {'id': 'long', 'input': 61440, 'output': 256}]
        verify_workload(dataset, rows)
        matrix = {'candidates': {'slow': {}, 'fast': {}, 'failed': {}}}
        completed = {'status': 'complete', 'config': {'stage': 'triage', 'matrix': matrix}}
        cells = [{'candidate': label, 'run': label, 'status': 'failed' if label == 'failed' else 'complete'}
                 for label in matrix['candidates']]
        measurements = [{'stage': 'triage', 'sampled_memory_pass': False},
                        {'stage': 'triage', 'sampled_memory_pass': True}]
        with mock.patch.object(runner, 'validate_run', return_value=completed), \
             mock.patch.object(runner, 'load', return_value={'cells': cells}), \
             mock.patch.object(verifier, 'verify', side_effect=measurements) as verify:
            admission = runner.admit_longscreen('period-006-test', matrix)
        self.assertEqual([row['candidate'] for row in admission if row['admitted']], ['slow', 'fast'])
        self.assertEqual([call.args[0] for call in verify.call_args_list], ['slow', 'fast'])

    def test_screen_comparison_keeps_workload_leaders_and_rejects_changed_recipe(self):
        names = ('short-winner', 'long-winner')
        matrix = {'candidates': dict.fromkeys(names), 'comparators': {'latency': names[0]}}
        triage = {name: {'status': 'complete', 'run': f'triage-{name}'} for name in names}
        longscreen = {name: {'status': 'complete', 'run': f'longscreen-{name}'} for name in names}
        admission = {'triage_run': 'triage', 'cells': [
            {'candidate': name, 'run': row['run'], 'triage_status': 'complete', 'admitted': True}
            for name, row in triage.items()]}

        def evidence(run, _root):
            stage, name = run.split('-', 1)
            workloads = ('short', 'long_generation') if stage == 'triage' else ('medium', 'long')
            seconds = 1 if name == (names[0] if stage == 'triage' else names[1]) else 2
            return {'stage': stage, 'run': run, 'cases': {case: {'seconds': seconds, 'request_sha256': case} for case in workloads},
                    'min_ram_bytes': 2**32, 'peak_gpu_mib': 7000, 'sampled_memory_pass': True, 'moe_cache': {}, 'kv_buffers': {}}

        with mock.patch.object(screening, 'read_block', side_effect=lambda _, stage, _root: (matrix, triage if stage == 'triage' else longscreen)), \
             mock.patch.object(screening, 'load', return_value=admission), \
             mock.patch.object(screening, 'verify', side_effect=evidence), \
             mock.patch.object(screening, 'profile', side_effect=lambda run, _root: run.split('-', 1)[1]) as recipe:
            measured = screening.comparison('triage', 'longscreen')
            self.assertEqual(measured['workload_leaders']['short'], names[0])
            self.assertEqual(measured['workload_leaders']['long'], names[1])
            recipe.side_effect = lambda run, _root: run
            with self.assertRaisesRegex(AssertionError, 'Placement changed'):
                screening.comparison('triage', 'longscreen')

    def test_quality_reference_falls_back_when_first_control_failed_memory(self):
        matrix = {'comparators': {'quality': ['cpu32', 'cpu33']}}
        manifest = {'status': 'complete', 'config': {'stage': 'longscreen', 'matrix': matrix}}
        rows = {'cells': [{'candidate': name, 'run': name, 'status': 'complete'} for name in ('cpu32', 'cpu33')]}
        evidence = [{'stage': 'longscreen', 'sampled_memory_pass': passed, 'min_ram_bytes': ram, 'peak_gpu_mib': 7100}
                    for passed, ram in ((False, 2**30), (True, 3 * 2**30))]
        with mock.patch.object(runner, 'validate_run', return_value=manifest), \
             mock.patch.object(runner, 'load', return_value=rows), \
             mock.patch.object(verifier, 'verify', side_effect=evidence):
            admission = runner.admit_quality_reference('period-006-test-longscreen', matrix)
        self.assertEqual(admission['selected'], 'cpu33')
        self.assertEqual([row['sampled_memory_pass'] for row in admission['candidates']], [False, True])

    def test_quality_admission_requires_both_boundary_requests_and_paging(self):
        names = ('qualified', 'missing-thought', 'paging', 'guard-stop')
        matrix = {'candidates': dict.fromkeys(names)}
        manifest = {'status': 'complete', 'config': {'stage': 'capacity', 'matrix': matrix}}
        summary = {'cells': [{'candidate': name, 'run': name, 'status': 'failed' if name == 'guard-stop' else 'complete'}
                             for name in names]}
        fitted = {'stage': 'capacity', 'cases': {'near_limit': {'quality': {'passed': True}}},
                  'native_thinking': {'passed': True}, 'sampled_memory_pass': True,
                  'paging_samples': 21, 'sustained_page_inputs_observed': False}
        evidence = [fitted, dict(fitted, native_thinking={'passed': False}), dict(fitted, sustained_page_inputs_observed=True)]
        with mock.patch.object(runner, 'validate_run', return_value=manifest), \
             mock.patch.object(runner, 'load', return_value=summary), \
             mock.patch.object(verifier, 'verify', side_effect=evidence) as verify:
            rows = runner.admit_quality_candidates('capacity', matrix)['cells']
        self.assertEqual([row['admitted'] for row in rows], [True, False, False, False])
        self.assertEqual([call.args[0] for call in verify.call_args_list], list(names[:3]))

    def test_confirmation_reuses_quality_margin_and_keeps_timing_control(self):
        matrix = {'candidates': {'control': {}, 'fast': {}, 'failed-quality': {}}, 'comparators': {'latency': 'control'}}
        manifest = {'status': 'complete', 'config': {'stage': 'quality', 'matrix': matrix}}
        control = [{'candidate': 'q4', 'run': 'q4-run', 'status': 'complete'}]
        candidate = [{'candidate': name, 'run': name, 'status': 'complete'} for name in ('fast', 'failed-quality')]
        boundary = {'capacity_block': 'boundary', 'cells': [
            {'candidate': row['candidate'], 'capacity_run': row['run'] + '-boundary', 'admitted': True} for row in candidate]}

        def score(group, recipe=None):
            name = group[0]['candidate']
            self.assertEqual(recipe, None if name == 'q4' else (name + '-boundary',))
            return {('humaneval', 'on'): {'passed': {'q4': 18, 'fast': 17, 'failed-quality': 16}[name], 'requests': {'x': 'same'}}}

        with mock.patch.object(runner, 'validate_run', return_value=manifest), \
             mock.patch.object(runner, 'load', side_effect=[{'cells': control}, boundary, {'cells': candidate}]), \
             mock.patch.object(ranking, 'profile', side_effect=lambda run: (run,)), \
             mock.patch.object(ranking, 'quality', side_effect=score):
            admission = runner.admit_confirmation('candidate-quality', 'control-quality', matrix)
        self.assertEqual(admission['candidates'], ['control', 'fast'])
        self.assertTrue(admission['timing_only_reference'])
        self.assertEqual(admission['cells'][0]['quality']['humaneval/on']['delta_from_reference'], -1)
        self.assertIn('outside quality margin', admission['cells'][1]['reason'])

    def test_screening_normalizes_each_trial_to_its_own_matched_reference(self):
        def report(block, candidate, reference_time, candidate_time):
            rows = {}
            for name, seconds in [('control', reference_time), (candidate, candidate_time)]:
                rows[name] = {'longscreen_run': f'{block}-{name}', 'triage_run': f'triage-{block}-{name}',
                              'sampled_memory_pass': True, 'min_ram_bytes': 4 * 2**30, 'peak_gpu_mib': 7000,
                              'relative_latency': seconds / reference_time,
                              'cases': {case: {'seconds': seconds, 'request_sha256': case} for case in ranking.WORKLOADS}}
            matrix = {'base_profile': 'base.json', 'model_manifests': {'iq3m': 'model.json'},
                      'candidates': {'control': {}, candidate: {'args': {'-ub': '256'}}}}
            return {'latency_reference': 'control', 'triage_block': 'triage-' + block,
                    'longscreen_block': block, 'matrix': matrix, 'measured': rows, 'incomplete': {}}

        first = report('first', 'better-relative', 100, 80)
        second = report('second', 'lower-raw-time', 50, 45)
        with mock.patch.object(screening, 'profile', return_value=('fixed-recipe',)):
            result = screening.combine([first, second])
            self.assertEqual(result['composite_order'], ['better-relative', 'lower-raw-time', 'control'])
            self.assertEqual(result['workload_leaders']['long'], 'better-relative')
            admission = screening.capacity_matrix([first, second], result)
            self.assertEqual(list(admission['candidates']), result['composite_order'])
            self.assertEqual(admission['screening_admission']['first_candidates'], ['better-relative', 'control'])
            self.assertEqual(admission['candidates']['lower-raw-time']['args']['-ub'], '256')
            second['measured']['control']['cases']['long']['request_sha256'] = 'different request'
            with self.assertRaisesRegex(AssertionError, 'Reference request changed'):
                screening.combine([first, second])
