import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "kcpp_concurrency_harness",
    ROOT / "tools" / "kcpp_concurrency_harness.py",
)
HARNESS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(HARNESS)
PROFILE_SPEC = importlib.util.spec_from_file_location(
    "kcpp_release_profiles",
    ROOT / "tools" / "kcpp_release_profiles.py",
)
PROFILES = importlib.util.module_from_spec(PROFILE_SPEC)
PROFILE_SPEC.loader.exec_module(PROFILES)


class HarnessTests(unittest.TestCase):
    def test_rejects_utf8_bom_profile(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.kcpps"
            path.write_bytes(b"\xef\xbb\xbf{}")
            with self.assertRaisesRegex(ValueError, "UTF-8 BOM"):
                HARNESS.load_profile(path)

    def test_mixed_slot_and_offload_proof(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "koboldcpp.log"
            path.write_text(
                "\n".join(
                    [
                        "offloaded 34/34 layers to GPU",
                        '[KCPP_BATCH] {"event":"slot_allocate","request_id":1,"slot":1,"active_workers":1}',
                        '[KCPP_BATCH] {"event":"batch_decode","iteration":1,"active_workers":4,"tokens":4,"slots":[1,2,3,4]}',
                        '[KCPP_BATCH] {"event":"slot_release","request_id":1,"slot":1,"active_workers":3,"drafted":4,"accepted":2,"rejected":2}',
                    ]
                ),
                encoding="utf-8",
            )
            proof = HARNESS.parse_telemetry(path)
            self.assertTrue(proof["full_gpu_offload_34_of_34"])
            self.assertEqual(proof["mixed_slot_decode_iterations"], 1)
            self.assertEqual(proof["active_workers_peak"], 4)
            self.assertEqual(proof["rejected_draft_tokens"], 2)

    def test_default_mtp_omits_draft_amount_and_disables_smartcache(self):
        profile = PROFILES.build(
            {"draftamount": 24, "smartcache": 5},
            context=90_112,
            workers=6,
            use_mtp=True,
            draft_amount=None,
            port=5002,
        )
        self.assertNotIn("draftamount", profile)
        self.assertEqual(profile["parallelrequests"], 6)
        self.assertEqual(profile["smartcache"], 0)
        self.assertTrue(profile["noshift"])
        self.assertEqual(profile["gpulayers"], 34)

    def test_profile_writer_is_utf8_without_bom(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profile.kcpps"
            PROFILES.write(path, {"label": "målt"})
            self.assertFalse(path.read_bytes().startswith(b"\xef\xbb\xbf"))
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["label"], "målt")


if __name__ == "__main__":
    unittest.main()
