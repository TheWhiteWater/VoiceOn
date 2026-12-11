#!/usr/bin/env python3
"""Voice bench: the same three paragraphs (ru with English terms, en, zh) through each GPU engine.

  .venv-tts/bin/python bench/voices.py OUT_DIR [engine ...]      # engines: voxcpm2 omnivoice

Writes OUT_DIR/<engine>_<lang>.wav and OUT_DIR/<engine>.json with generation time, speech length and peak GPU
memory per paragraph. The second run of each paragraph is the measured one (the first warms the model up).
Numbers from here go into engines/catalog.json; model cards are never quoted as measurements.
"""
import json, pathlib, sys, time

import numpy as np
import soundfile as sf
import torch

MODELS = pathlib.Path.home() / "Models" / "tts"
TEXTS = {
    "ru": ("Чтобы запустить эксплойт EternalRomance, откройте msfconsole и найдите модуль по номеру MS17-010. "
           "Затем укажите RHOSTS и LHOST, выберите полезную нагрузку Meterpreter и нажмите exploit. Если Windows "
           "Defender не заблокирует соединение, через пару секунд у вас будет сессия на целевой машине."),
    "en": ("To launch the EternalRomance exploit, open msfconsole and search for the module by its number, "
           "MS17-010. Then set RHOSTS and LHOST, pick the Meterpreter payload and run exploit. If Windows Defender "
           "does not block the connection, you will have a session on the target within a couple of seconds."),
    "zh": ("要运行永恒浪漫漏洞利用，请打开 msfconsole，并按编号 MS17-010 搜索模块。然后设置 RHOSTS 和 LHOST，"
           "选择 Meterpreter 载荷并执行 exploit。如果 Windows Defender 没有拦截连接，几秒钟后你就能在目标机器上获得会话。"),
}


class VoxCPM2:
    def __init__(self):
        from voxcpm import VoxCPM
        self.m = VoxCPM.from_pretrained(str(MODELS / "VoxCPM2"), load_denoiser=False)
        self.sr = self.m.tts_model.sample_rate

    def say(self, text, lang, duration=None):
        return np.asarray(self.m.generate(text=text, cfg_value=2.0, inference_timesteps=10), dtype=np.float32)


class OmniVoice:
    def __init__(self):
        from omnivoice import OmniVoice as OV
        self.m = OV.from_pretrained(str(MODELS / "OmniVoice"), device_map="cuda:0", dtype=torch.float16)
        self.sr = 24000

    def say(self, text, lang, duration=None):
        names = {"ru": "Russian", "en": "English", "zh": "Chinese"}
        return np.asarray(self.m.generate(text=text, language=names[lang], instruct="female, middle-aged",
                                          duration=duration)[0], dtype=np.float32)


ENGINES = {"voxcpm2": VoxCPM2, "omnivoice": OmniVoice}


def main():
    out = pathlib.Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
    for name in sys.argv[2:] or list(ENGINES):
        torch.cuda.empty_cache(); torch.cuda.reset_peak_memory_stats()
        t = time.time(); eng = ENGINES[name]()
        torch.cuda.synchronize()
        res = {"engine": name, "load_s": round(time.time() - t, 1),
               "vram_loaded_gb": round(torch.cuda.memory_allocated() / 2**30, 2), "texts": {}}
        print(f"{name}: загрузка {res['load_s']} с, память {res['vram_loaded_gb']} ГБ", flush=True)
        for lang, text in TEXTS.items():
            try:
                eng.say(text[:60], lang)                                    # warm-up
                torch.cuda.reset_peak_memory_stats(); t = time.time()
                wav = eng.say(text, lang); torch.cuda.synchronize(); dt = time.time() - t
                sf.write(out / f"{name}_{lang}.wav", wav, eng.sr)
                r = {"gen_s": round(dt, 1), "speech_s": round(len(wav) / eng.sr, 1),
                     "vram_peak_gb": round(torch.cuda.max_memory_allocated() / 2**30, 2)}
            except Exception as e:
                r = {"error": f"{type(e).__name__}: {e}"[:300]}
            res["texts"][lang] = r
            print(f"  {lang}: {r}", flush=True)
        if name == "omnivoice":                                             # can it hit a set length?
            fit = {}
            for target in (8.0, 12.0):
                wav = eng.say(TEXTS["ru"][:150], "ru", duration=target)
                fit[str(target)] = round(len(wav) / eng.sr, 2)
                sf.write(out / f"omnivoice_ru_{int(target)}s.wav", wav, eng.sr)
            res["duration_fit"] = fit
            print(f"  заданная длительность -> вышло: {fit}", flush=True)
        (out / f"{name}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
        del eng; torch.cuda.empty_cache()


if __name__ == "__main__":
    main()
