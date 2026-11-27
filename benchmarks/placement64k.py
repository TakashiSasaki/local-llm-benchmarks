"""Stream fixed-length load cases and preserve the exact evaluated token IDs."""
import hashlib
import json
import random
import re
import time
import urllib.request

from local_llm_benchmarks.study import ROOT, load, save

FIXTURE = ROOT / 'datasets/placement64k/v1/fixture.json'
MARKER = 'PLACEMENT_NOTEBOOK_INSERT'


def token_prompt(tokenize, rendered, fixture, size, near):
    prefix, suffix = rendered.split(MARKER)
    beginning, ending = tokenize(prefix), tokenize(suffix)
    budget = size - len(beginning) - len(ending)
    assert budget > 0
    marks = [tokenize(f'\nAUDIT {key}: {value}\n') for key, value in fixture['expected'].items()] if near else []
    records = tokenize(''.join(fixture['record'].format(index=i) for i in range(budget // 32 + 2)))
    assert len(records) >= budget
    if near:
        fill = budget - sum(map(len, marks))
        body = marks[0] + records[:fill // 2] + marks[1] + records[fill // 2:fill] + marks[2]
    else:
        body = records[:budget]
    return beginning + body + ending


def collect(path, endpoint, model, stage, repeat):
    fixture = load(FIXTURE)
    save(path / 'configs/workload.json', {'fixture': fixture, 'sha256': hashlib.sha256(FIXTURE.read_bytes()).hexdigest(), 'stage': stage, 'repeat': repeat})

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

    timing = fixture['timing']
    cases = {
        'screen': [fixture['near_limit'], *timing],
        'triage': [timing[0], timing[-1]],
        'longscreen': timing[1:3],
        'capacity': [fixture['near_limit']],
        'confirmation': list(timing),
    }[stage]
    if stage == 'confirmation':
        random.Random(65536 + repeat).shuffle(cases)
    rows = []
    for name, size, count in [['warmup', 128, 64], *cases]:
        near = name == 'near_limit'
        instruction = fixture['near_limit_request' if near else 'timing_request']
        rendered = api('/apply-template', {'messages': [{'role': 'user', 'content': f'{MARKER}\n\n{instruction}'}], 'chat_template_kwargs': {'enable_thinking': False}})['prompt']
        # The disjoint confirmation records use another range of synthetic entry IDs.
        source = dict(fixture)
        if stage == 'confirmation':
            source['record'] = source['record'].replace('{index:05d}', 'confirm-{index:05d}')
        prompt = token_prompt(tokenize, rendered, source, size, near)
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
    save(path / 'summary.json', summary)
    return summary
