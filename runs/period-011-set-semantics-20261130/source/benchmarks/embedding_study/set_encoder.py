"""Encode an unordered collection, preserving word order within each member."""
import argparse
from dataclasses import dataclass
import json
from pathlib import Path

import torch
import torch.nn.functional as F
from transformers import AutoConfig, AutoModel, AutoTokenizer


METHODS = ("text", "packed", "mask_only", "positions_only", "independent", "set_attention")
# Published text input budget, including each member's special tokens.
MAX_TOKENS = 8192


@dataclass
class Embedding:
    vector: torch.Tensor
    # Each vector pools only the member's own content tokens after contextualization.
    members: dict[str, torch.Tensor]


def unit_mean(rows):
    return F.normalize(rows.mean(dim=0), dim=0)


def set_layout(lengths, method, window):
    """Return RoPE positions and the two additive [batch, head, query, key] masks."""
    if method not in METHODS[1:]:
        raise ValueError(f"Unknown packed method: {method}")
    local = torch.cat([torch.arange(n) for n in lengths])
    packed = torch.arange(len(local))
    owner = torch.repeat_interleave(torch.arange(len(lengths)), torch.tensor(lengths))
    same = owner[:, None] == owner[None, :]
    within_window = (packed[:, None] - packed[None, :]).abs() <= window
    if method in ("mask_only", "independent", "set_attention"):
        # Within one member, packed and member-local distances are identical.
        within_window &= same
    full = same if method == "independent" else torch.ones_like(same)
    positions = packed if method in ("packed", "mask_only") else local

    def bias(allowed):
        return torch.zeros_like(allowed, dtype=torch.float32).masked_fill_(~allowed, -torch.inf)[None, None]

    return positions[None], {"sliding_attention": bias(within_window), "full_attention": bias(full)}


class SetEncoder:
    def __init__(self, model_dir):
        self.tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True)
        config = AutoConfig.from_pretrained(model_dir, local_files_only=True)
        if config.model_type != "embedding_gemma2":
            raise ValueError("Expected an EmbeddingGemma 2 checkpoint")
        config.vision_config = config.audio_config = None
        model, info = AutoModel.from_pretrained(
            model_dir, config=config, local_files_only=True, dtype=torch.float32,
            attn_implementation="eager", output_loading_info=True,
        )
        if info["missing_keys"] or info["mismatched_keys"]:
            raise ValueError(f"Incomplete text checkpoint: {info}")
        self.backbone = model.language_model.eval()

    @staticmethod
    def check_length(length):
        if length > MAX_TOKENS:
            raise ValueError(f"{length} input tokens exceed the {MAX_TOKENS}-token text budget")

    @torch.inference_mode()
    def text(self, text, spans):
        """Native text embedding and embeddings of the given character spans."""
        tokens = self.tokenizer(text, return_offsets_mapping=True, return_tensors="pt")
        offsets = tokens.pop("offset_mapping")[0]
        self.check_length(offsets.shape[0])
        hidden = self.backbone(**tokens).last_hidden_state[0]
        parts = {}
        for name, (start, end) in spans.items():
            inside = (offsets[:, 0] < end) & (offsets[:, 1] > start) & (offsets[:, 1] > offsets[:, 0])
            if not inside.any():
                raise ValueError(f"No content tokens cover {name!r}")
            parts[name] = unit_mean(hidden[inside])
        return Embedding(unit_mean(hidden), parts)

    @torch.inference_mode()
    def encode(self, items, method="set_attention"):
        if isinstance(items, str):
            raise TypeError("Pass a collection of strings")
        items = list(items)
        if not items or any(not isinstance(x, str) or not x.strip() for x in items):
            raise ValueError("A set must contain at least one nonblank string and no blank members")
        items = list(dict.fromkeys(items))  # Strict set semantics, preserve supplied order.
        if method == "text":
            spans = {}
            start = 0
            for item in items:
                spans[item] = (start, start + len(item))
                start += len(item) + len(", ")
            return self.text(", ".join(items), spans)

        tokens = self.tokenizer(items, return_special_tokens_mask=True, padding=False)
        lengths = [len(ids) for ids in tokens["input_ids"]]
        self.check_length(sum(lengths))
        positions, masks = set_layout(lengths, method, self.backbone.config.sliding_window)
        ids = torch.tensor([token for member in tokens["input_ids"] for token in member])
        hidden = self.backbone(input_ids=ids[None], position_ids=positions, attention_mask=masks).last_hidden_state[0]
        members = {}
        votes = []
        for item, rows, special in zip(items, hidden.split(lengths), tokens["special_tokens_mask"], strict=True):
            content = ~torch.tensor(special, dtype=torch.bool)
            if not content.any():
                raise ValueError(f"No content tokens in {item!r}")
            members[item] = unit_mean(rows[content])
            votes.append(unit_mean(rows))  # Native mean pool per item, including its BOS/EOS.
        return Embedding(unit_mean(torch.stack(votes)), members)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--method", choices=METHODS, default="set_attention")
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("items", nargs="+")
    args = parser.parse_args()
    torch.set_num_threads(args.threads)
    embedding = SetEncoder(args.model_dir).encode(args.items, args.method)
    print(json.dumps({"set": embedding.vector.tolist(),
                      "members": {k: v.tolist() for k, v in embedding.members.items()}}, ensure_ascii=False))
