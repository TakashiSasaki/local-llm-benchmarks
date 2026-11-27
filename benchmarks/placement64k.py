"""Stream fixed-length load cases and preserve the exact evaluated token IDs."""
import hashlib
import json
import re
import time
import urllib.error
import urllib.request

from local_llm_benchmarks.output_errors import read_output_parser_error
from local_llm_benchmarks.placement64k import (
    NATIVE_INPUT_MIN, NATIVE_INPUT_TARGET, fixture_path, native_request, native_result, workload_cases,
)
from local_llm_benchmarks.study import load, save

MARKER = 'PLACEMENT_NOTEBOOK_INSERT'


def token_prompt(tokenize, rendered, fixture, size, near):
    prefix, suffix = rendered.split(MARKER)
    beginning, ending = tokenize(prefix), tokenize(suffix)
    budget = size - len(beginning) - len(ending)
    assert budget > 0
    marks = [tokenize(f'\nAUDIT {key}: {value}\n') for key, value in fixture['expected'].items()] if near else []
    templates = fixture.get('records') or [fixture['record']]
    records = tokenize(''.join(templates[i % len(templates)].format(index=i) for i in range(budget // 32 + 2)))
    assert len(records) >= budget
    if near:
        fill = budget - sum(map(len, marks))
        body = marks[0] + records[:fill // 2] + marks[1] + records[fill // 2:fill] + marks[2]
    else:
        body = records[:budget]
    return beginning + body + ending


def collect_native_thinking(path, api, tokenize, model, fixture):
    # The chat API receives text. Find the longest complete record sequence within the token target.
    low, high = 1, NATIVE_INPUT_TARGET // 32 + 2
    raw = None
    while low <= high:
        count = (low + high) // 2
        request = native_request(model, fixture, count)
        render_request = {key: request[key] for key in ('messages', 'chat_template_kwargs')}
        rendered = api('/apply-template', render_request)['prompt']
        tokens = tokenize(rendered)
        if len(tokens) <= NATIVE_INPUT_TARGET:
            raw = {'record_count': count, 'request': request, 'rendered': rendered, 'prompt_token_ids': tokens}
            low = count + 1
        else:
            high = count - 1
    assert raw is not None and len(raw['prompt_token_ids']) >= NATIVE_INPUT_MIN, 'Native chat prompt did not reach the target interval'
    destination = path / 'raw/near_limit_thinking.json'
    save(destination, raw)
    started = time.monotonic()
    try:
        raw['response'] = api('/v1/chat/completions', raw['request'])
    except urllib.error.HTTPError as error:
        raw['response'] = read_output_parser_error(error)
        raw['http_status'] = error.code
    finally:
        raw.update(started_monotonic=started, seconds=time.monotonic() - started)
        save(destination, raw)
    evidence = native_result(raw, fixture['expected'])
    save(path / 'summaries/native_thinking.json', evidence)
    return evidence


def collect(path, endpoint, model, stage, repeat):
    fixture_file = fixture_path(stage)
    fixture = load(fixture_file)
    workload = {'fixture': fixture, 'sha256': hashlib.sha256(fixture_file.read_bytes()).hexdigest(), 'stage': stage, 'repeat': repeat}
    if stage == 'capacity':
        workload['native_thinking'] = True
    save(path / 'configs/workload.json', workload)

    def request(route, payload=None):
        data = None if payload is None else json.dumps(payload).encode()
        return urllib.request.urlopen(urllib.request.Request(endpoint + route, data=data, headers={'Content-Type': 'application/json'}), timeout=1800)

    def api(route, payload=None):
        with request(route, payload) as reply:
            return json.load(reply)

    props = api('/props')
    assert props['model_alias'] == model and props['total_slots'] == 1
    assert props['default_generation_settings']['n_ctx'] == 65536

    def tokenize(content):
        return api('/tokenize', {'content': content, 'add_special': False, 'parse_special': True})['tokens']

    cases = workload_cases(fixture, stage, repeat)
    rows = []
    for name, size, count in [['warmup', 128, 64], *cases]:
        near = name == 'near_limit'
        instruction = fixture['near_limit_request' if near else 'timing_request']
        rendered = api('/apply-template', {'messages': [{'role': 'user', 'content': f'{MARKER}\n\n{instruction}'}], 'chat_template_kwargs': {'enable_thinking': False}})['prompt']
        prompt = token_prompt(tokenize, rendered, fixture, size, near)
        payload = {'prompt': prompt, 'stream': True, 'return_tokens': True, 'n_predict': count,
                   'temperature': 0, 'top_k': 0, 'top_p': 1, 'min_p': 0, 'repeat_penalty': 1,
                   'seed': 42, 'ignore_eos': True, 'cache_prompt': False}
        assert len(prompt) == size and size + count < 65536
        raw = {'id': name, 'repeat': repeat, 'rendered_with_marker': rendered, 'request': payload, 'events': []}
        destination = path / 'raw' / f'{name}.json'
        save(destination, raw)
        first = None
        start = time.monotonic()
        try:
            with request('/completion', payload) as reply:
                for line in reply:
                    if not line.startswith(b'data:'):
                        continue
                    data = line[5:].strip()
                    if data == b'[DONE]':
                        break
                    arrival = time.monotonic() - start
                    event = json.loads(data)
                    raw['events'].append(event)
                    if first is None and (event.get('content') or event.get('tokens')):
                        first = arrival
        finally:
            raw.update(started_monotonic=start, seconds=time.monotonic() - start, ttft=first)
            save(destination, raw)
        final = raw['events'][-1]
        times = final['timings']
        assert first is not None and final.get('stop') and not final.get('truncated')
        assert times['predicted_n'] == count and times['prompt_n'] == size, times
        assert final.get('stop_type') == 'limit', final.get('stop_type')
        content = ''.join(item.get('content', '') for item in raw['events'])
        quality = None
        if near:
            match = re.search(r'\{[^{}]*\}', content)
            parsed = {}
            if match:
                try:
                    parsed = json.loads(match[0])
                except ValueError:
                    pass
            quality = {'actual': parsed, 'expected': fixture['expected'], 'passed': parsed == fixture['expected']}
        row = {'id': name, 'input': size, 'output': count, 'seconds': raw['seconds'], 'ttft': first,
               'timings': times, 'finish': final['stop_type'], 'quality': quality}
        rows.append(row)
        save(path / 'summaries/cases.json', rows)
        print(json.dumps({'event': 'placement_case', **row}), flush=True)
    summary = {'benchmark': 'placement64k', 'outcome': 'passed', 'cases': rows,
               'draft_tokens': sum(x['timings'].get('draft_n', 0) for x in rows),
               'accepted_draft_tokens': sum(x['timings'].get('draft_n_accepted', 0) for x in rows)}
    if stage == 'capacity':
        summary['native_thinking'] = collect_native_thinking(path, api, tokenize, model, fixture)
        if not summary['native_thinking']['passed'] or not rows[-1]['quality']['passed']:
            summary['outcome'] = 'failed'
    save(path / 'summary.json', summary)
    return summary
