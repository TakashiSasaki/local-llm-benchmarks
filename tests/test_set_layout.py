"""Catch physical-position leakage when members extend beyond a sliding window."""
from importlib.util import find_spec
from pathlib import Path
import sys
import unittest


@unittest.skipUnless(find_spec("torch") and find_spec("transformers"), "requires the text inference environment")
class SetLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks/embedding_study"))
        import torch
        from set_encoder import family_layout, focused_layout, set_layout
        cls.torch = torch
        cls.layout = staticmethod(set_layout)
        cls.focused = staticmethod(focused_layout)
        cls.family = staticmethod(family_layout)

    def test_reordering_unequal_blocks_permutes_both_axes(self):
        # A test radius of one exercises window boundaries on a seven-token input.
        pos, mask = self.layout([3, 4], "set_attention", 1)
        reversed_pos, reversed_mask = self.layout([4, 3], "set_attention", 1)
        p = [3, 4, 5, 6, 0, 1, 2]
        self.assertTrue(self.torch.equal(pos[:, p], reversed_pos))
        for key in mask:
            self.assertTrue(self.torch.equal(mask[key][:, :, p, :][:, :, :, p], reversed_mask[key]))
        local = mask["sliding_attention"][0, 0]
        self.assertEqual(local[0, 1].item(), 0)
        self.assertTrue(self.torch.isneginf(local[0, 2]))
        self.assertTrue(self.torch.isneginf(local[2, 3]))
        self.assertTrue((mask["full_attention"] == 0).all())

    def test_controls_change_the_requested_factor(self):
        pos, main = self.layout([2, 3], "set_attention", 8)
        flat, masked = self.layout([2, 3], "mask_only", 8)
        reset, dense = self.layout([2, 3], "positions_only", 8)
        _, isolated = self.layout([2, 3], "independent", 8)
        self.assertEqual(flat.tolist(), [[0, 1, 2, 3, 4]])
        self.assertEqual(pos.tolist(), [[0, 1, 0, 1, 2]])
        self.assertTrue(self.torch.equal(reset, pos))
        self.assertTrue(all(self.torch.equal(masked[k], main[k]) for k in main))
        self.assertTrue((dense["sliding_attention"] == 0).all())
        self.assertTrue(self.torch.isneginf(isolated["full_attention"][0, 0, 1, 2]))

    def test_peers_share_positions_and_connect_only_through_prefix(self):
        pos, masks = self.focused(2, [2, 3], 2)
        self.assertEqual(pos.tolist(), [[0, 1, 2, 3, 2, 3, 4]])
        full = masks["full_attention"][0, 0]
        self.assertEqual(full[1, 6].item(), 0)
        self.assertEqual(full[6, 1].item(), 0)
        self.assertTrue(self.torch.isneginf(full[2, 4]))
        self.assertTrue(self.torch.isneginf(masks["sliding_attention"][0, 0, 1, 6]))
        p = [0, 1, 4, 5, 6, 2, 3]
        _, reversed_masks = self.focused(2, [3, 2], 2)
        for key in masks:
            self.assertTrue(self.torch.equal(masks[key][:, :, p, :][:, :, :, p], reversed_masks[key]))

    def test_family_mask_is_sensitive_to_regrouping_but_not_block_order(self):
        pos, masked = self.family([2, 2, 2], "family_mask", 10)
        other_pos, dense = self.family([2, 2, 2], "family_positions", 10)
        serial_pos, serial = self.family([2, 2, 2], "family_serial", 10)
        self.assertEqual(pos.tolist(), [[0, 1, 2, 1, 2, 1, 2, 3]])
        self.assertTrue(self.torch.equal(pos, other_pos))
        self.assertEqual(serial_pos.tolist(), [list(range(8))])
        self.assertTrue(all(self.torch.equal(serial[k], dense[k]) for k in dense))
        outer_swap = [0, 3, 4, 1, 2, 5, 6, 7]
        noun_swap = [0, 1, 4, 3, 2, 5, 6, 7]
        for p in (outer_swap, noun_swap):
            self.assertTrue(self.torch.equal(pos[:, p], pos))
            for mask in dense.values():
                self.assertTrue(self.torch.equal(mask[:, :, p, :][:, :, :, p], mask))
        local = masked["sliding_attention"]
        self.assertTrue(self.torch.equal(local[:, :, outer_swap, :][:, :, :, outer_swap], local))
        self.assertFalse(self.torch.equal(local[:, :, noun_swap, :][:, :, :, noun_swap], local))

    def test_family_boundaries_and_local_window_follow_unequal_sequences(self):
        a, masks = self.family([2, 4], "family_mask", 1)
        b, reversed_masks = self.family([4, 2], "family_mask", 1)
        p = [0, 3, 4, 5, 6, 1, 2, 7]
        self.assertTrue(self.torch.equal(a[:, p], b))
        for key in masks:
            self.assertTrue(self.torch.equal(masks[key][:, :, p, :][:, :, :, p], reversed_masks[key]))
