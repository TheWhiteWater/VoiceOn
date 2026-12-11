"""The GPU worker (worker/tts_worker.py). Runs in the worker's own environment:

  .venv-tts/bin/python -m unittest tests/test_worker.py

and is skipped where torch or transformers are missing (the server's environment)."""
import pathlib, sys, threading, time, unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "worker"))
try:
    import torch
    from transformers import WhisperConfig, WhisperForConditionalGeneration
    import tts_worker
except Exception as e:                                    # noqa: BLE001 — not the worker's environment
    tts_worker = None
    reason = f"worker environment missing: {e}"


@unittest.skipIf(tts_worker is None, "worker environment missing")
class WhisperOutput(unittest.TestCase):
    def tiny(self):
        cfg = WhisperConfig(vocab_size=64, d_model=16, encoder_layers=1, decoder_layers=1, encoder_attention_heads=2,
                            decoder_attention_heads=2, encoder_ffn_dim=16, decoder_ffn_dim=16, num_mel_bins=8,
                            max_source_positions=8, max_target_positions=8, pad_token_id=0,
                            bos_token_id=1, eos_token_id=2, decoder_start_token_id=3)
        return WhisperForConditionalGeneration(cfg)

    def test_an_output_layer_left_unloaded_is_the_token_embedding(self):
        # 2026-12-06: Whisper's checkpoint has no proj_out (it is the decoder's token embedding); once transformers
        # left it on the meta device, .to("cuda") failed and recognition fell back to the CPU (139 s, not ~20 s)
        m = self.tiny()
        m.proj_out.weight = torch.nn.Parameter(torch.empty(64, 16, device="meta"))
        tts_worker.tie_output(m)
        self.assertFalse(m.proj_out.weight.is_meta)
        self.assertIs(m.proj_out.weight, m.model.decoder.embed_tokens.weight)

    def test_a_tied_model_is_left_as_it_is(self):
        m = self.tiny()
        w = m.proj_out.weight
        tts_worker.tie_output(m)
        self.assertIs(m.proj_out.weight, w)


@unittest.skipIf(tts_worker is None, "worker environment missing")
class Loading(unittest.TestCase):
    def test_a_model_asked_for_by_two_requests_at_once_is_loaded_once(self):
        made = []

        class Slow:
            def __init__(self):
                made.append(1)
                time.sleep(0.2)

        tts_worker.ENGINES["slow-test"] = Slow
        try:
            got = []
            ts = [threading.Thread(target=lambda: got.append(tts_worker.engine("slow-test"))) for _ in range(3)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            self.assertEqual(len(made), 1)
            self.assertTrue(all(g is got[0] for g in got))
        finally:
            tts_worker.ENGINES.pop("slow-test", None)
            tts_worker.loaded.pop("slow-test", None)


if __name__ == "__main__":
    unittest.main()
