"""Read b12751 debug-node assignments and the MCT1 MoE cache trace."""
import collections
import re
import struct

from local_llm_benchmarks.study import load, sha

NODE = re.compile(r'node #\s*\d+ \(([^)]+)\):\s*(.*?)\s+\([^)]*\) \[\s*(\S+)\s+[^]]*\] use=\d+,c=1:')


def scheduler_nodes(server_log):
    summary = {}
    for op, name, device in NODE.findall(server_log):
        op = op.strip()
        entry = summary.setdefault(device, {}).setdefault(op, {'assignments': 0, 'example_nodes': []})
        entry['assignments'] += 1
        if name not in entry['example_nodes'] and len(entry['example_nodes']) < 3:
            entry['example_nodes'].append(name)
    assert summary, 'No scheduler debug-node events found'
    return summary


def routed_experts(data):
    assert data[:4] == b'MCT1', 'Unexpected routing trace format'
    offset = 4

    def read(fmt):
        nonlocal offset
        layout = struct.Struct('<' + fmt)
        values = layout.unpack_from(data, offset)
        offset += layout.size
        return values

    layers, experts_per_token, group_count = read('3I')
    limits = {}
    for _ in range(group_count):
        _, expert_count, layer_count = read('3I')
        for layer in read(f'{layer_count}I'):
            assert layer < layers and layer not in limits
            limits[layer] = expert_count
        read('2d3Q')
        (tensor_count,) = read('I')
        read(f'{tensor_count}Q')
    frequencies = collections.defaultdict(collections.Counter)
    lookups = 0
    while offset < len(data):
        layer, used, count = read('3i')
        assert layer in limits and 0 < used <= limits[layer] and 0 < count and count % used == 0
        ids = read(f'{count}i')
        assert all(0 <= expert < limits[layer] for expert in ids)
        frequencies[layer].update(ids)
        lookups += 1
    assert lookups > 0, 'No expert lookups recorded'
    return {'model_layers': layers, 'experts_per_token': experts_per_token, 'lookups': lookups,
            'layers': {layer: {'selections': sum(counts.values()), 'distinct_experts': len(counts),
                               'most_selected': counts.most_common(10)} for layer, counts in sorted(frequencies.items())}}


def dispatch_evidence(parent, server_log):
    env = load(parent / 'configs/diagnostic-environment.json')
    assert env['GGML_SCHED_DEBUG'] == '2'
    trace = None
    if 'LLAMA_MOE_CACHE_TRACE' in env:
        path = parent / 'logs/moe-routing.trace'
        trace = {'sha256': sha(path), **routed_experts(path.read_bytes())}
    return {'scheduler_assignments': scheduler_nodes(server_log), 'routing_trace': trace}
