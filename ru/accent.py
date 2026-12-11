#!/usr/bin/env python3
"""Context-aware stress for Russian TTS text via RUAccent.

  python3 accent.py in.txt > out.txt      # text with '+' before every stressed vowel (Silero notation)

Loads once (~3 min on first import: the omograph model), then ~fast per paragraph. Words that already
carry a '+' (our translit STRESS/PHRASES overrides) are respected. Works around a RUAccent/onnxruntime
mismatch: the per-word accent model expects token_type_ids that the tokenizer does not emit.
"""
import re, sys, numpy as np

_acc = None


def load():
    global _acc
    if _acc is None:
        from ruaccent import RUAccent
        engine = RUAccent()
        engine.load(omograph_model_size="turbo3.1", use_dictionary=True, tiny_mode=False)
        # RUAccent 1.5.8.3 passes the tokenizer output straight to ONNX. Version 1.6
        # prepares the feed itself and owns its decoding. Keep the legacy adjustment
        # local to this instance, so other RUAccent consumers keep their own tokenizer.
        word_model = getattr(engine, "accent_model", None)
        if hasattr(word_model, "render_stress"):
            tokenizer = word_model.tokenizer
            required_inputs = {item.name for item in word_model.session.get_inputs()}

            def onnx_tokens(*args, **kwargs):
                encoded = tokenizer(*args, **kwargs)
                inputs = {key: value for key, value in encoded.items() if key in required_inputs}
                if "token_type_ids" in required_inputs and "token_type_ids" not in inputs:
                    inputs["token_type_ids"] = np.zeros_like(inputs["input_ids"])
                return inputs

            word_model.tokenizer = onnx_tokens
        _acc = engine
    return _acc


def accent(text):
    """Stress a paragraph. Pre-marked words (with '+') are protected from RUAccent and restored after."""
    acc = load()
    keep = {}
    def hide(m):
        key = f"QQ{len(keep)}QQ"; keep[key] = m.group(0); return key
    protected = re.sub(r"[А-Яа-яЁё]*\+[А-Яа-яЁё+]*", hide, text)
    out = acc.process_all(protected)
    for key, val in keep.items():
        out = re.sub(key, val, out, flags=re.I)
    return out


if __name__ == "__main__":
    src = open(sys.argv[1], encoding="utf-8").read() if len(sys.argv) > 1 else sys.stdin.read()
    sys.stdout.write("\n".join(accent(p) if p.strip() else p for p in src.split("\n")))
