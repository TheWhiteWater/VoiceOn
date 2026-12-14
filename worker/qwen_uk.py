"""Ukrainian video synthesis. Private socket to the VoiceOn server, no listener."""
import json
import os
import socket
import sys
import traceback
from pathlib import Path

os.environ.setdefault("MIOPEN_FIND_MODE", "FAST")
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
os.environ["USE_HUB_KERNELS"] = "0"

import numpy as np
import torch
from qwen_tts import Qwen3TTSModel

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = "Добрий день. Сьогодні я розповім, як це працює, і покажу все на простому прикладі."


def main():
    with socket.socket(fileno=int(sys.argv[1])) as channel, channel.makefile("rwb") as stream:
        tts = Qwen3TTSModel.from_pretrained(sys.argv[2], device_map="cuda:0", dtype=torch.bfloat16,
                                           attn_implementation="sdpa")
        prompts = {}
        while True:
            channel.settimeout(300)
            try:
                line = stream.readline()
            except TimeoutError:
                return
            if not line:
                return
            channel.settimeout(None)
            req = json.loads(line)
            try:
                ref = req["ref"]
                if ref not in prompts:
                    prompts[ref] = tts.create_voice_clone_prompt(
                        ref_audio=str(ROOT / "cache" / "voices" / ref), ref_text=REFERENCE)
                # The Ukrainian fine-tune reuses the base checkpoint's Russian language ID.
                clips, rate = tts.generate_voice_clone(
                    text=req["texts"], language="russian", voice_clone_prompt=prompts[ref],
                    non_streaming_mode=True, max_new_tokens=req["limit"])
                if rate != 24000 or len(clips) != len(req["texts"]):
                    raise ValueError("unexpected Qwen audio format")
                audio = [np.asarray(c, dtype="<f4").tobytes() for c in clips]
            except (RuntimeError, ValueError, OSError, TypeError, IndexError):
                traceback.print_exc()
                stream.write(b"null\n")
            else:
                stream.write((json.dumps(list(map(len, audio))) + "\n").encode())
                for clip in audio:
                    stream.write(clip)
            stream.flush()


if __name__ == "__main__":
    main()
