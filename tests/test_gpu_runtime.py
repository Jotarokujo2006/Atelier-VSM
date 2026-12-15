from contextlib import contextmanager
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from audio.gpu_runtime import recognize


class GPUFallbackTest(unittest.TestCase):
    def test_gpu_failure_retries_the_same_model_and_beam_on_cpu(self):
        gpu, cpu = Mock(), Mock()
        gpu.transcribe.side_effect = RuntimeError("CUDA out of memory")
        segment = SimpleNamespace(start=0, end=1, text="Montage", words=[])
        cpu.transcribe.return_value = (iter([segment]), SimpleNamespace(language="fr"))
        factory = Mock(side_effect=[gpu, cpu])
        args = SimpleNamespace(model="large-v3", whisper_device="cuda", threads=8,
                               language="fr", beam_size=5, no_vad=False)
        @contextmanager
        def measure(*args):
            yield
        timings = {}
        with patch.dict("sys.modules", {"faster_whisper": SimpleNamespace(WhisperModel=factory)}):
            rows, _ = recognize([], args, timings, measure)
        self.assertEqual(rows[0]["text"], "Montage")
        self.assertEqual(args.whisper_device, "cpu")
        self.assertTrue(timings["gpu_fallback"])
        self.assertEqual([c.kwargs["device"] for c in factory.call_args_list], ["cuda", "cpu"])
        self.assertEqual(cpu.transcribe.call_args.kwargs["beam_size"], 5)
