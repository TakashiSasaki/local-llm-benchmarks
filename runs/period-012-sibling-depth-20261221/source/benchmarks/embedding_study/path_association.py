"""Embed a path set and its component associations with one EmbeddingGemma 2 forward call."""

import argparse
from itertools import chain
import json
from pathlib import Path

import torch

from depth_encoder import depth_layout, layer_hooks
from path_cases import clean, render
from path_encoder import PathEncoder
from relation_cases import texts
from relation_embedding import AssociationEncoder
from set_encoder import SetEncoder, unit_mean


@torch.inference_mode()
def packed_lookup(encoder, paths):
    rows = clean(paths)
    for row in rows:
        render(row)
    names = texts(rows)
    if any(not s.strip() for s in names):
        raise ValueError("A file stem must be nonempty")
    pieces = [encoder.tokenize(text) for text in names]
    lengths = list(map(len, pieces))
    encoder.encoder.check_length(sum(lengths))
    model = encoder.backbone
    positions, masks = depth_layout(lengths, model.config.sliding_window)
    ids = torch.tensor([list(chain.from_iterable(pieces))])
    # layer_hooks also checks that each decoder block was visited exactly once.
    with layer_hooks(model, (False,) * len(model.layers), masks):
        z = model(input_ids=ids, position_ids=positions, attention_mask=masks[False]).last_hidden_state[
            0
        ]
    embeddings = {s: unit_mean(part).numpy() for s, part in zip(names, z.split(lengths), strict=True)}
    return embeddings, sum(lengths)


def encode(encoder, paths, seed=12021):
    table, n = packed_lookup(encoder, paths)
    outputs = AssociationEncoder(table, seed).encode(paths)
    return {
        "input_tokens": n,
        "unit_count": len(table),
        "path_count": len(clean(paths)),
        **{k: v.tolist() for k, v in outputs.items() if k in ("path_mean", "association", "combined")},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", required=True, type=Path)
    parser.add_argument(
        "--input", required=True, type=Path, help="UTF-8 JSON array of arrays of path components"
    )
    args = parser.parse_args()
    torch.set_num_threads(4)
    base = SetEncoder(args.model_dir)
    base.backbone.requires_grad_(False)
    result = encode(PathEncoder(base), json.loads(args.input.read_text(encoding="utf-8-sig")))
    print(json.dumps(result))
