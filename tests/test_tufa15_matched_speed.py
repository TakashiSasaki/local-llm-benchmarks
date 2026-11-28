"""Check the distinction between model generation and streamed token ID delivery."""

import pathlib
import sys
import unittest

root = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "src"), str(root / "benchmarks")]
from tufa15_matched_speed import SAMPLER, text_hash, tokens_hash, verify_trace


def trace():
    text = "日本語の入力"
    prompt = [10, 20, 30]
    return {
        "case": "short", "user_text": text, "text_sha256": text_hash(text),
        "request": {"prompt": prompt, "n_predict": 2, **SAMPLER}, "prompt_sha256": tokens_hash(prompt),
        "start_monotonic": 100.0, "ttft": 0.1, "seconds": 0.2, "event_elapsed_seconds": [0.1, 0.2],
        "events": [{"tokens": [42], "content": "応答"}, {
            "stop": True, "truncated": False, "stop_type": "limit",
            "tokens_predicted": 2, "tokens_evaluated": len(prompt),
            "generation_settings": SAMPLER,
            "timings": {"prompt_n": len(prompt), "predicted_n": 2, "cache_n": 0},
        }],
    }


class StreamTokenAccounting(unittest.TestCase):
    def test_valid_generation_can_have_fewer_streamed_ids(self):
        self.assertEqual(verify_trace(trace())["output"], 2)

    def test_inconsistent_generation_count_is_rejected(self):
        raw = trace()
        raw["events"][-1]["tokens_predicted"] = 1
        with self.assertRaisesRegex(ValueError, "Terminal token counters"):
            verify_trace(raw)


if __name__ == "__main__":
    unittest.main()
