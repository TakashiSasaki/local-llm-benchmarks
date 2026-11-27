"""Reject mismatched workload or quality requests before ranking 64K candidates."""
import pathlib
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import rank_placement64k as ranking
from verify_placement64k import FIXTURE, load, sha, verify_workload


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
