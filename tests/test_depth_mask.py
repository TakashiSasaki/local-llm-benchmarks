"""Exercise a narrow virtual window and ensure per-call hooks cannot leak to the next call."""
from importlib.util import find_spec
from pathlib import Path
import sys
import unittest


@unittest.skipUnless(find_spec("torch") and find_spec("transformers"), "requires inference packages")
class DepthMaskTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks/embedding_study"))

    def test_virtual_radius_and_block_permutation(self):
        import torch
        from depth_encoder import depth_layout
        positions, masks = depth_layout([4,3], 1)
        self.assertEqual(positions.tolist(), [[0,1,2,3,0,1,2]])
        self.assertEqual(masks[True]["sliding_attention"][0,0,0,4], 0)
        self.assertTrue(torch.isneginf(masks[False]["full_attention"][0,0,0,4]))
        self.assertTrue(torch.isneginf(masks[True]["sliding_attention"][0,0,0,6]))
        order = [4,5,6,0,1,2,3]
        _, rev = depth_layout([3,4], 1)
        for opened in (False,True):
            for kind,mask in masks[opened].items():
                self.assertTrue(torch.equal(mask[:,:,order,:][:,:,:,order],rev[opened][kind]))

    def test_unique_schedules(self):
        from depth_encoder import open_layers
        schedules={open_layers(edge,m) for edge in ("lower","upper") for m in range(25)}
        self.assertEqual(len(schedules),48)
        self.assertEqual(open_layers("lower",2,4),(True,True,False,False))
        self.assertEqual(open_layers("upper",2,4),(False,False,True,True))

    def test_hook_cleanup_on_exception(self):
        import torch
        from types import SimpleNamespace
        from depth_encoder import depth_layout, layer_hooks
        class Block(torch.nn.Module):
            def forward(self, x, attention_mask=None):
                self.mask=attention_mask
                return x
        block=Block()
        model=SimpleNamespace(layers=[block],config=SimpleNamespace(layer_types=["sliding_attention"]))
        _, masks=depth_layout([3,3],1)
        x=torch.ones(1,6,2)
        with self.assertRaisesRegex(RuntimeError,"interrupted"):
            with layer_hooks(model,[True],masks,slice(1,2)) as states:
                block(x,attention_mask=None)
                self.assertIs(block.mask,masks[True]["sliding_attention"])
                self.assertEqual(tuple(states[0].shape),(1,2))
                raise RuntimeError("interrupted")
        block(x)
        self.assertIsNone(block.mask)
        self.assertFalse(block._forward_pre_hooks)
        self.assertFalse(block._forward_hooks)
