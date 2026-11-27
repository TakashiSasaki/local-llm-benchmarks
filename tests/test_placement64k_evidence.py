"""Reject mismatched workload or quality requests before ranking 64K candidates."""
import pathlib
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'scripts'))
import rank_placement64k as ranking
import run_placement64k as runner
import verify_placement64k as verifier
from local_llm_benchmarks.placement64k import CONFIRMATION_FIXTURE, FIXTURE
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
        result = verifier.moe_cache_evidence(startup + '\n' + shutdown)
        self.assertEqual(result['allocations'][0]['mib'], 254.2)
        self.assertEqual(result['allocations'][0]['configured_cpu_share_percent'], 50)
        self.assertEqual(result['shutdown_counters'][0]['misses_on_cpu'], 6)
        with self.assertRaises(AssertionError):
            verifier.moe_cache_evidence(shutdown.replace('(6 on', '(13 on'))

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
             mock.patch.object(ranking, 'verify', return_value={'cases': {'near_limit': {'quality': {'passed': True}}}, 'sampled_memory_pass': True}):
            result = ranking.rank({key: candidates[key] for key in ('base', 'fast')}, candidates, candidates, 'base', 'control')

        self.assertEqual(result['recommendation']['candidate'], 'base')
        self.assertIn('quality requests differ', result['excluded']['fast'])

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
