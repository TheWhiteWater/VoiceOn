"""Run with .venv-tts/bin/python bench/omni_steps.py logs/omni-trial [--asr].
Measure the real batch call without starting or modifying either VoiceOn server.
Use cached speaker references from this installation and new, fixed sample texts.
"""
import argparse
import json
from pathlib import Path
import statistics
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from worker import tts_worker as worker
from worker.tts_worker import np, sf, torch

SAMPLES = {
    "ru": ("male, elderly", [
        "Сегодня утром мы приехали на станцию немного раньше обычного.",
        "Поезд уже ушёл?",
        "Нет, до отправления осталось двадцать пять минут.",
        "Тогда я успею купить кофе и позвонить домой.",
    ]),
    "en": ("male, middle-aged", [
        "We arrived at the station a little earlier than usual this morning.",
        "Has the train left yet?",
        "No, we still have twenty five minutes before it leaves.",
        "Then I have time to buy a coffee and call home.",
    ]),
    "zh": ("male, low pitch", [
        "今天早上，我们比平时早一点到了车站。",
        "火车已经开走了吗？",
        "还没有，离发车还有二十五分钟。",
        "那我还有时间买杯咖啡，给家里打个电话。",
    ]),
}
STEPS = (32, 16, 8)


def distance(a, b):
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, row = row, [i]
        for j, y in enumerate(b, 1):
            row.append(min(prev[j] + 1, row[-1] + 1, prev[j-1] + (x != y)))
    return row[-1]


def normalize(text):
    chars = ''.join(c for c in text.lower().replace("ё", "е") if c.isalnum())
    for written in ("двадцатьпять", "twentyfive", "二十五"):
        chars = chars.replace(written, "25")
    return chars


def recognize(rows, out):
    from scipy.signal import resample_poly
    asr = worker.WhisperEngine()
    for lang, (_, texts) in SAMPLES.items():
        subset = [r for r in rows if r["lang"] == lang]
        ref = normalize(''.join(texts))
        for start in range(0, len(subset), 3):
            group = subset[start:start+3]
            clips = [resample_poly(sf.read(out / r["file"], dtype="float32")[0], 2, 3) for r in group]
            inputs = asr.proc.feature_extractor(clips, sampling_rate=16000, return_tensors="pt",
                                               return_attention_mask=True)
            ids = asr.m.generate(inputs.input_features.to('cuda:0', torch.float16),
                                 attention_mask=inputs.attention_mask.to('cuda:0'), language=lang, task="transcribe",
                                 num_beams=3, return_timestamps=False)
            transcripts = asr.proc.tokenizer.batch_decode(ids, skip_special_tokens=True)
            for row, text in zip(group, transcripts):
                row.update(transcript=text, edits=distance(ref, normalize(text)), chars=len(ref))
                print(row["file"], row["edits"], text, flush=True)


def measure(out, rounds):
    engine = worker.OmniVoiceEngine()
    rows = []
    for lang, (voice, texts) in SAMPLES.items():
        items = [dict(text=t, lang=lang, voice=voice) for t in texts]
        engine.speaker(lang, voice)
        engine.synth_batch(items)
        for n in range(rounds):
            for steps in STEPS[n % len(STEPS):] + STEPS[:n % len(STEPS)]:
                torch.manual_seed(123 + n)
                torch.cuda.synchronize()
                t = time.perf_counter()
                clips, sr = engine.synth_batch(items, steps=steps)
                torch.cuda.synchronize()
                elapsed = time.perf_counter() - t
                assert len(clips) == len(items)
                assert all(len(c) and np.isfinite(c).all() and np.max(np.abs(c)) > 1e-5 for c in clips)
                name = f"{lang}-{steps}-{n}.wav"
                audio = np.concatenate([np.concatenate([c, np.zeros(sr // 5, np.float32)]) for c in clips])
                sf.write(out / name, audio, sr)
                row = dict(file=name, lang=lang, steps=steps, seed=123+n, seconds=round(elapsed, 4),
                           audio=round(sum(map(len, clips)) / sr, 3))
                print(row, flush=True)
                rows.append(row)
                (out / "timings.json").write_text(json.dumps(rows, indent=2))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--asr", action="store_true")
    parser.add_argument("--asr-only", action="store_true")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("--rounds must be positive")
    out = args.out
    if args.asr_only:
        rows = json.loads((out / "timings.json").read_text())
    else:
        out.mkdir(parents=True, exist_ok=False)
        rows = measure(out, args.rounds)
    if args.asr or args.asr_only:
        torch.cuda.empty_cache()
        recognize(rows, out)
        (out / "transcripts.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False))
    for lang in SAMPLES:
        for steps in STEPS:
            group = [r for r in rows if r["lang"] == lang and r["steps"] == steps]
            print(lang, steps, 'median', statistics.median(r['seconds'] for r in group),
                  'edits', [r.get('edits') for r in group])


if __name__ == "__main__":
    main()
