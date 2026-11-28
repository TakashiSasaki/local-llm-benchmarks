"""Pinned workloads for the exploratory and independent 64K measurements."""
import json
import random

from local_llm_benchmarks.study import ROOT

FIXTURE = ROOT / 'datasets/placement64k/v1/fixture.json'
CONFIRMATION_FIXTURE = FIXTURE.with_name('confirmation.json')
NATIVE_INPUT_MIN = 64_000
NATIVE_INPUT_TARGET = 64_512
NATIVE_OUTPUT_LIMIT = 768
NATIVE_REASONING_BUDGET = 256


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
        'dispatch': [['dispatch_prefill', 4096, 16], ['dispatch_decode', 128, 128]],
    }[stage]


def native_prompt(fixture, record_count):
    records = [fixture['record'].format(index=index) for index in range(record_count)]
    start, middle, end = (f'\nAUDIT {key}: {fixture["expected"][key]}\n' for key in ('start', 'middle', 'end'))
    midpoint = record_count // 2
    instruction = '\nVerify the three AUDIT records briefly. Return only a JSON object with the exact values for start, middle and end.'
    return start + ''.join(records[:midpoint]) + middle + ''.join(records[midpoint:]) + end + instruction


def native_request(model, fixture, record_count):
    return {'model': model, 'messages': [{'role': 'user', 'content': native_prompt(fixture, record_count)}],
            'chat_template_kwargs': {'enable_thinking': True}, 'stream': False, 'cache_prompt': False,
            'temperature': 0, 'top_k': 0, 'top_p': 1, 'min_p': 0, 'repeat_penalty': 1, 'seed': 42,
            'max_tokens': NATIVE_OUTPUT_LIMIT, 'reasoning_budget_tokens': NATIVE_REASONING_BUDGET}


def native_result(raw, expected):
    response = raw['response']
    choice = next(iter(response.get('choices', [])), {})
    message = choice.get('message', {})
    usage = response.get('usage', {})
    prompt = usage.get('prompt_tokens')
    output = usage.get('completion_tokens')
    total = usage.get('total_tokens')
    cached = (usage.get('prompt_tokens_details') or {}).get('cached_tokens')
    reasoning = bool((message.get('reasoning_content') or message.get('reasoning') or '').strip())
    try:
        answer = json.loads(message.get('content') or '')
    except (TypeError, ValueError):
        answer = None
    finish = choice.get('finish_reason')
    budget_passed = (
        prompt == len(raw['prompt_token_ids']) and NATIVE_INPUT_MIN <= prompt <= NATIVE_INPUT_TARGET
        and isinstance(output, int) and 0 < output <= NATIVE_OUTPUT_LIMIT
        and total == prompt + output <= 65_536 and cached == 0
    )
    return {'passed': budget_passed and reasoning and finish == 'stop' and answer == expected,
            'prompt_tokens': prompt, 'completion_tokens': output, 'total_tokens': total, 'cached_tokens': cached,
            'finish_reason': finish, 'reasoning_observed': reasoning, 'expected': expected, 'actual': answer,
            'http_status': raw.get('http_status', 200), 'seconds': raw['seconds']}
