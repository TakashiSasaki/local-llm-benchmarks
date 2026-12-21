"""Build a conservative same-parent Embedding MCP request from inspect_input output.

This experiment uses synthetic, slash-separated names only. It never scans a disk.
"""

from collections import defaultdict

DELIM = "<eos><bos>"


def group_paths(paths, canonical=True):
    unique = list(dict.fromkeys(paths))
    if not unique or any(
        not name.startswith("/")
        or any(not p for p in name.split("/")[1:])
        or "<" in name
        or ">" in name
        for name in unique
    ):
        raise ValueError("Expected absolute paths with no empty components or special tokens")
    groups = defaultdict(list)
    for text in sorted(unique) if canonical else unique:
        groups[text.rsplit("/", 1)[0]].append(text)
    if 2 * (len(groups) - 1) > 64:
        raise ValueError("Would exceed the observed 64-rule limit")
    return list(groups.values())


def inspect_request(paths, canonical=True):
    groups = group_paths(paths, canonical)
    return {
        "model": "embeddinggemma2",
        "input": DELIM.join(x for g in groups for x in g),
        "include_tokens": True,
    }


def embed_request(paths, layout, canonical=True, word=None):
    groups = group_paths(paths, canonical)
    ids = layout["token_ids"]
    count = len(ids)
    starts = [i for i, token in enumerate(ids) if token == 2]
    ends = [i + 1 for i, token in enumerate(ids) if token == 1]
    if (
        len(starts) != sum(map(len, groups))
        or starts[0] != 0
        or ends != starts[1:] + [count]
        or count != layout["token_count"]
        or count > 2048
    ):
        raise ValueError("Invalid BOS/EOS, token count or out of the tested range")
    positions = [i for s, e in zip(starts, ends, strict=True) for i in range(e - s)]
    starts.append(count)
    rules = []
    lengths = []
    index = 0
    for group in groups:
        a, b = starts[index], starts[index + len(group)]
        if b - a > 512:
            raise ValueError("A group exceeds the local attention window")
        lengths.append(b - a)
        for left, right in ((0, a), (b, count)):
            if left < right:
                rules.append({"query": [a, b], "key": [left, right], "action": "block"})
        index += len(group)
    query = inspect_request(paths, canonical)
    query.pop("include_tokens")
    query.update(
        encoding="f32_base64",
        position_ids=positions,
        mask={"preset": "native", "layout_id": layout["layout_id"], "rules": rules},
    )
    if word is not None:
        if not word or query["input"].count(word) != 1:
            raise ValueError("A single target match is required")
        query["pool_span"] = {"match_text": word}
    return query, lengths


def check_reply(request, response):
    spans = response["resolved_spans"].get("rules", [])
    expected = [
        {"index": i, "query": x["query"], "key": x["key"]}
        for i, x in enumerate(request["mask"]["rules"])
    ]
    if (
        response["position_ids"] != request["position_ids"]
        or spans != expected
        or response["layout_id"] != request["mask"]["layout_id"]
        or response["token_count"] != len(request["position_ids"])
    ):
        raise ValueError("Position IDs, rules, layout or token count differ from the request")
