import types
import unittest
from pathlib import Path

import koboldcpp


ROOT = Path(__file__).resolve().parents[1]
CPP = (ROOT / "gpttype_adapter.cpp").read_text(encoding="utf-8")


def batch_args(**overrides):
    values = {
        "parallelrequests": 4,
        "model_param": "model.gguf",
        "noshift": True,
        "smartcontext": False,
        "smartcache": 0,
        "draftmodel": "",
        "usemtp": False,
        "enableguidance": False,
    }
    values.update(overrides)
    return types.SimpleNamespace(**values)


class PythonEligibilityTests(unittest.TestCase):
    def setUp(self):
        self.original_args = getattr(koboldcpp, "args", None)

    def tearDown(self):
        koboldcpp.args = self.original_args

    def rejection(self, **overrides):
        koboldcpp.args = batch_args(**overrides)
        return koboldcpp.continuous_batching_python_rejection({}, 1)

    def test_ordinary_batching_is_eligible(self):
        self.assertIsNone(self.rejection())

    def test_builtin_mtp_is_eligible(self):
        self.assertIsNone(self.rejection(usemtp=True))

    def test_smartcache_has_specific_rejection(self):
        self.assertEqual(self.rejection(smartcache=5), "smartcache")

    def test_external_draft_model_remains_rejected(self):
        self.assertEqual(self.rejection(draftmodel="draft.gguf"), "external_draft_model")

    def test_legacy_state_modes_have_specific_rejections(self):
        self.assertEqual(self.rejection(noshift=False), "context_shift")
        self.assertEqual(self.rejection(smartcontext=True), "smart_context")


class NativeArchitectureTests(unittest.TestCase):
    def test_speculative_state_is_sized_for_configured_slots(self):
        self.assertIn("common_speculative_init(spec_params, spec_n_seq)", CPP)
        self.assertNotIn("common_speculative_init(spec_params, 1)", CPP)

    def test_each_request_owns_speculative_state(self):
        for member in (
            "spec_draft",
            "spec_i_batch",
            "spec_ckpt",
            "sampler_checkpoint",
            "drafted_token_count",
            "accepted_draft_token_count",
        ):
            self.assertIn(member, CPP)

    def test_batch_cleanup_clears_target_and_draft_sequences(self):
        self.assertIn("batch_clear_slot_sequences_locked(req)", CPP)
        self.assertIn("llama_get_memory(draft_ctx)", CPP)

    def test_mtp_batching_is_explicitly_supported(self):
        self.assertIn("batch_mtp_enabled()", CPP)
        self.assertIn("!draft_ctx || batch_mtp_enabled()", CPP)

    def test_decode_telemetry_contains_mixed_slot_composition(self):
        self.assertIn('"event":"batch_decode"', CPP)
        self.assertIn('"active_workers"', CPP)
        self.assertIn('"slots"', CPP)


if __name__ == "__main__":
    unittest.main()
