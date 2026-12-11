"""Speak a phrase on a GPU using the installed weights and an empty, offline Hub cache."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import numpy as np


def main():
    with TemporaryDirectory(prefix="voiceon-offline-gpu-") as tmp:
        root = Path(tmp)
        os.environ.update(HF_HOME=str(root), HF_HUB_CACHE=str(root / "hub"), HF_HUB_OFFLINE="1")
        os.environ.pop("USE_HUB_KERNELS", None)  # exercise a fresh installation's default
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "worker"))
        import tts_worker

        if not tts_worker.torch.cuda.is_available():
            raise SystemExit("A CUDA or ROCm GPU is required for this test.")
        tts_worker.VOICES = root / "voices"
        engine = tts_worker.OmniVoiceEngine()
        clips, rate = engine.synth_batch([{"text": "Good morning.", "lang": "en"}])
        audio, = clips
        assert rate > 0 and audio.size > rate / 5, "No playable speech was generated"
        rms = np.sqrt(np.mean(audio.astype(np.float64) ** 2))
        assert np.isfinite(rms) and rms > 0.003, "Speech samples are silent or invalid"
        print(f"Offline GPU speech passed ({audio.size / rate:.2f} s, RMS {rms:.4f})")


if __name__ == "__main__":
    main()
