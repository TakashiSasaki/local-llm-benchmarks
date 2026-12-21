"""EmbeddingGemma 2: one serial backbone call for a set of ordered path or word components."""
import argparse
from dataclasses import dataclass
from functools import lru_cache
import itertools
import json
import math
from pathlib import Path

import torch

from depth_encoder import depth_layout, layer_hooks, open_layers
from path_cases import clean, render
from set_encoder import SetEncoder, bias, unit_mean


@dataclass
class Output:
    vectors: torch.Tensor
    target: torch.Tensor | None
    layers: torch.Tensor | None
    tokens: int


def schedule(name):
    if name == "closed":
        return "lower", 0
    if name == "open":
        return "upper", 24
    edge, number = name.split("-")
    if edge not in ("lower","upper","parent","balanced"):
        raise ValueError(f"Unknown schedule {name}")
    return edge, int(number)


def masks_for(rows, lengths, name, radius):
    edge, m = schedule(name)
    opened = open_layers("upper" if edge=="upper" else "lower", m)
    positions, masks = depth_layout(lengths, radius)
    if edge == "parent":
        owners = {}
        groups = [owners.setdefault(row[:-1], len(owners)) for row in rows]
        keys = torch.tensor(groups).repeat_interleave(torch.tensor(lengths))
        parent = bias(keys[None,:] == keys[:,None])
        for kind in masks[True]:
            masks[True][kind] += parent
    elif edge == "balanced":
        owners = torch.arange(len(rows)).repeat_interleave(torch.tensor(lengths))
        extra = (owners[None,:] != owners[:,None]).float() * (-math.log(max(1,len(rows)-1)))
        for kind in masks[True]:
            masks[True][kind] += extra[None,None]
    return positions, masks, opened


class PathEncoder:
    """The underlying backbone must not be shared with other simultaneous forward calls."""
    def __init__(self, encoder):
        self.encoder = encoder
        self.tokenizer = encoder.tokenizer
        self.backbone = encoder.backbone
        if len(self.backbone.layers) != 24:
            raise ValueError("Expected the 24-block text backbone")

    @lru_cache(maxsize=4096)
    def tokenize(self, text):
        ids = self.tokenizer(text)["input_ids"]
        if ids[0] != self.tokenizer.bos_token_id or ids[-1] != self.tokenizer.eos_token_id:
            raise ValueError("Expected a BOS and an EOS for every list")
        return tuple(ids)

    def target_slice(self, items, pieces, target):
        row_index, word = target
        text = items[row_index]
        if not text.endswith("/" + word + ".txt"):
            raise ValueError("Expected the target file stem before .txt")
        end = len(text)-4
        start = end-len(word)
        offsets = self.tokenizer(text,return_offsets_mapping=True)["offset_mapping"]
        indices = [j for j,(a,b) in enumerate(offsets) if a < end and b > start and b > a]
        actual = [pieces[row_index][j] for j in indices]
        if not indices or actual != self.tokenizer(word,add_special_tokens=False)["input_ids"]:
            raise ValueError(f"Inconsistent target tokenization: {word}")
        offset = sum(len(x) for x in pieces[:row_index])
        return slice(offset+indices[0],offset+indices[-1]+1)

    @torch.inference_mode()
    def encode(self, sequences, method="lower-06", kind="path", target=None):
        rows = clean(sequences)
        if method.startswith("parent-") and kind != "path":
            raise ValueError("Parent masks require path components")
        items = [render(row,kind) for row in rows]
        if len(set(items)) != len(items):
            raise ValueError("Ambiguous serialization of distinct sequences")
        pieces = [self.tokenize(text) for text in items]
        lengths = list(map(len,pieces))
        total = sum(lengths)
        self.encoder.check_length(total)
        span = self.target_slice(items,pieces,target) if target is not None else None
        positions, masks, opened = masks_for(rows,lengths,method,self.backbone.config.sliding_window)
        ids = torch.tensor([list(itertools.chain.from_iterable(pieces))])
        with layer_hooks(self.backbone, opened, masks, span) as states:
            hidden = self.backbone(input_ids=ids,position_ids=positions,attention_mask=masks[False]).last_hidden_state[0]
        votes = torch.stack([unit_mean(h) for h in hidden.split(lengths)])
        result = torch.stack([unit_mean(votes),unit_mean(hidden)])
        if span is None:
            return Output(result,None,None,total)
        # Store unnormalized word means so layer distances can be rescored in float64.
        return Output(result,unit_mean(hidden[span]),torch.stack(states).mean(dim=1),total)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir",type=Path,required=True)
    parser.add_argument("--input",type=Path,required=True,help="UTF-8 JSON array of arrays of components")
    parser.add_argument("--kind",choices=("path","words"),default="path")
    parser.add_argument("--method",default="lower-06")
    args = parser.parse_args()
    torch.set_num_threads(4)
    encoder = PathEncoder(SetEncoder(args.model_dir))
    sequences = json.loads(args.input.read_text(encoding="utf-8-sig"))
    result = encoder.encode(sequences,args.method,args.kind)
    print(json.dumps({"tokens":result.tokens,"set":result.vectors[0].tolist(),
                      "all_tokens":result.vectors[1].tolist()}))
