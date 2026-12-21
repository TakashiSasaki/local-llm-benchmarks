"""Use same-parent path attention and independent component embeddings in a single call."""

import argparse
from functools import lru_cache
from itertools import chain
import json
from pathlib import Path

import numpy as np
import torch

from depth_encoder import layer_hooks
from joint_cases import features
from path_cases import clean, render
from path_encoder import PathEncoder, masks_for
from relation_cases import texts, stem
from set_encoder import SetEncoder, unit_mean


class HierarchyEncoder:
    def __init__(self, encoder):
        self.encoder = encoder

    @lru_cache(maxsize=4096)
    def stem_slice(self, path):
        name = render(path)
        term = stem(path[-1])
        if not term.strip():
            raise ValueError("A nonempty file stem is required")
        start = name.rfind("/") + 1
        stop = start + len(term)
        result = self.encoder.tokenizer(name, return_offsets_mapping=True)
        ids = [
            i for i, (a, b) in enumerate(result["offset_mapping"]) if b > a and b > start and a < stop
        ]
        if (
            not ids
            or result["offset_mapping"][ids[0]][0] != start
            or result["offset_mapping"][ids[-1]][1] != stop
        ):
            raise ValueError(f"Ambiguous token boundary for file stem {term}")
        return slice(ids[0], ids[-1] + 1)

    @torch.inference_mode()
    def lookup(self, paths):
        rows = clean(paths)
        spans = [self.stem_slice(p) for p in rows]
        names = texts(rows)
        blocks = [self.encoder.tokenize(x) for x in names]
        lengths = list(map(len, blocks))
        self.encoder.encoder.check_length(sum(lengths))
        model = self.encoder.backbone
        # A per-component private group cannot collide with the string-valued path prefixes.
        owners = rows + [(None, i, None) for i in range(len(rows), len(names))]
        pos, masks, schedule = masks_for(owners, lengths, "parent-24", model.config.sliding_window)
        ids = torch.tensor([list(chain.from_iterable(blocks))])
        with layer_hooks(model, schedule, masks):
            out = model(input_ids=ids, position_ids=pos, attention_mask=masks[False]).last_hidden_state[
                0
            ]
        chunks = out.split(lengths)
        lookup = {text: unit_mean(chunk).numpy() for text, chunk in zip(names, chunks, strict=True)}
        stems = np.stack([unit_mean(chunks[i][span]).numpy() for i, span in enumerate(spans)])
        return lookup, stems, sum(lengths)

    def encode(self, paths, seed=12021):
        lookup, stems, n = self.lookup(paths)
        return features(paths, lookup, stems, seed), stems, n


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument(
        "--input", type=Path, required=True, help="JSON array of arrays of string components"
    )
    parser.add_argument("--seed", default=12021, type=int)
    parser.add_argument("--include-stems", action="store_true")
    args = parser.parse_args()
    torch.set_num_threads(4)
    base = SetEncoder(args.model_dir)
    base.backbone.requires_grad_(False)
    raw = json.loads(args.input.read_text(encoding="utf-8-sig"))
    vectors, stems, n = HierarchyEncoder(PathEncoder(base)).encode(raw, args.seed)
    result = {"tokens": n, "unique": len(stems), "vectors": {k: v.tolist() for k, v in vectors.items()}}
    if args.include_stems:
        result["stems"] = [
            {"path": render(row), "embedding": v.tolist()}
            for row, v in zip(clean(raw), stems, strict=True)
        ]
    print(json.dumps(result))
