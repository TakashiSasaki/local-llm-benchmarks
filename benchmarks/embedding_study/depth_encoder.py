"""One backbone call with independently positioned phrases and a mask set at each layer."""
import argparse
from contextlib import ExitStack, contextmanager
import json

import torch

from set_encoder import SetEncoder, bias, unit_mean


def open_layers(edge, m, depth=24):
    if edge not in ("upper", "lower") or not 0 <= m <= depth:
        raise ValueError("Use upper/lower and a layer count within the backbone depth")
    return tuple(i >= depth - m if edge == "upper" else i < m for i in range(depth))


def depth_layout(lengths, radius):
    positions = torch.cat([torch.arange(n) for n in lengths])
    owners = torch.arange(len(lengths)).repeat_interleave(torch.tensor(lengths))
    same = owners[:, None] == owners[None, :]
    local = (positions[:, None] - positions[None, :]).abs() <= radius
    masks = {False: {"full_attention": bias(same), "sliding_attention": bias(same & local)},
             True: {"full_attention": bias(torch.ones_like(same)), "sliding_attention": bias(local)}}
    return positions[None], masks


@contextmanager
def layer_hooks(backbone, schedule=None, masks=None, target=None):
    """Capture unprojected post-block target tokens. Hooks are scoped to this serial call."""
    trace = []
    visits = []
    with ExitStack() as stack:
        for index, layer in enumerate(backbone.layers):
            if schedule is not None:
                mask = masks[schedule[index]][backbone.config.layer_types[index]]
                def replace_mask(module, args, kwargs, index=index, mask=mask):
                    visits.append(index)
                    return args, {**kwargs, "attention_mask": mask}
                stack.callback(layer.register_forward_pre_hook(replace_mask, with_kwargs=True).remove)
            if target is not None:
                def capture(module, args, output):
                    trace.append(output[0, target].clone())
                stack.callback(layer.register_forward_hook(capture).remove)
        yield trace
    if schedule is not None and visits != list(range(len(backbone.layers))):
        raise RuntimeError("Expected one visit to each layer in a single backbone pass")
    if target is not None and len(trace) != len(backbone.layers):
        raise RuntimeError("Missing post-block target states")


class DepthEncoder:
    def __init__(self, encoder):
        self.encoder = encoder
        self.model = encoder.backbone
        self.tokenizer = encoder.tokenizer

    @torch.inference_mode()
    def encode(self, items, edge, m, target=None, trace=False):
        if isinstance(items, str):
            raise TypeError("Pass a collection of phrases")
        items = list(dict.fromkeys(items))
        if not items or any(not isinstance(x, str) or not x.strip() for x in items):
            raise ValueError("Expected nonempty phrases")
        parts = self.tokenizer(items)["input_ids"]
        lengths = [len(part) for part in parts]
        if any(part[0] != self.tokenizer.bos_token_id or part[-1] != self.tokenizer.eos_token_id
               or len(part) < 3 for part in parts):
            raise ValueError("Each phrase requires BOS, content and EOS")
        self.encoder.check_length(sum(lengths))
        pos, masks = depth_layout(lengths, self.model.config.sliding_window)
        schedule = open_layers(edge, m, len(self.model.layers))
        span = None
        if target is not None:
            i = items.index(target)
            start = sum(lengths[:i])
            span = slice(start + 1, start + lengths[i] - 1)
        if trace and span is None:
            raise ValueError("A layer trace requires a target")
        ids = torch.tensor([sum(parts, [])])
        with layer_hooks(self.model, schedule, masks, span if trace else None) as states:
            hidden = self.model(input_ids=ids, position_ids=pos, attention_mask=masks[False]).last_hidden_state[0]
        phrases = torch.stack([unit_mean(chunk) for chunk in hidden.split(lengths)])
        return (torch.stack([unit_mean(phrases), unit_mean(hidden)]),
                unit_mean(hidden[span]) if span is not None else None,
                torch.stack(states) if trace else None)

    @torch.inference_mode()
    def anchor(self, text, word):
        if not text.startswith(word + " "):
            raise ValueError("Expected a word-initial reference span")
        tokens = self.tokenizer(text, return_offsets_mapping=True, return_tensors="pt")
        offsets = tokens.pop("offset_mapping")[0]
        target = (offsets[:, 0] < len(word)) & (offsets[:, 1] > offsets[:, 0])
        ids = tokens["input_ids"][0, target].tolist()
        if ids != self.tokenizer(word, add_special_tokens=False)["input_ids"]:
            raise ValueError("Reference and probe target tokenization differ")
        with layer_hooks(self.model, target=target) as states:
            hidden = self.model(**tokens).last_hidden_state[0]
        return torch.stack(states), unit_mean(hidden[target])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--edge", choices=["upper","lower"], required=True)
    parser.add_argument("--m", type=int, required=True)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("items", nargs="+")
    args = parser.parse_args()
    torch.set_num_threads(args.threads)
    vectors, _, _ = DepthEncoder(SetEncoder(args.model_dir)).encode(args.items, args.edge, args.m)
    print(json.dumps({"phrase": vectors[0].tolist(), "all_tokens": vectors[1].tolist()}))
