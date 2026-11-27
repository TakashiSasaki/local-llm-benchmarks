"""Pinned workloads for the exploratory and independent 64K measurements."""
import random

from local_llm_benchmarks.study import ROOT

FIXTURE = ROOT / 'datasets/placement64k/v1/fixture.json'
CONFIRMATION_FIXTURE = FIXTURE.with_name('confirmation.json')


def fixture_path(stage):
    return CONFIRMATION_FIXTURE if stage == 'confirmation' else FIXTURE


def workload_cases(fixture, stage, repeat):
    timing = fixture['timing']
    if stage == 'confirmation':
        cases = list(timing)
        random.Random(65536 + repeat).shuffle(cases)
        return cases
    return {
        'screen': [fixture['near_limit'], *timing],
        'triage': [timing[0], timing[-1]],
        'longscreen': timing[1:3],
        'capacity': [fixture['near_limit']],
    }[stage]
