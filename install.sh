#!/bin/sh
# Install VoiceOn in this checkout. Run "sh install.sh --help" for the supported modes.
set -eu
export HF_HUB_DISABLE_TELEMETRY=1
CDPATH= cd -- "$(dirname -- "$0")"
here=$(pwd -P)

usage() {
  echo "Usage: sh install.sh [--cpu] [--extension-id ID]"
  echo "  --cpu              Install the Russian/English page reader without GPU packages or video models."
  echo "  --extension-id ID  Register a Chrome Web Store installation instead of the local extension folder."
}

cpu_only=false
extension_id=
while [ "$#" -gt 0 ]; do
  case "$1" in
    --cpu) cpu_only=true ;;
    --extension-id)
      if [ "$#" -lt 2 ]; then usage >&2; exit 2; fi
      extension_id=$2
      case "$extension_id" in *[!a-p]*|'') usage >&2; exit 2 ;; esac
      if [ "${#extension_id}" != 32 ]; then usage >&2; exit 2; fi
      shift ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
  esac
  shift
done

command -v uv >/dev/null || { echo "Install uv from https://docs.astral.sh/uv/ and rerun this command."; exit 1; }
command -v ffmpeg >/dev/null || { echo "Install ffmpeg with your package manager and rerun this command."; exit 1; }
command -v python3 >/dev/null || { echo "Install python3 for the browser helper and rerun this command."; exit 1; }

gpu=
if [ "$cpu_only" = false ]; then
  rocm_info=$(command -v rocminfo || true)
  if [ -z "$rocm_info" ]; then rocm_info=${ROCM_PATH:-/opt/rocm}/bin/rocminfo; fi
  if [ -x "$rocm_info" ] && "$rocm_info" 2>/dev/null | grep -Eq 'Name:[[:space:]]+gfx[0-9]'; then
    gpu=rocm7.2
  elif command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi -L 2>/dev/null | grep -q '^GPU '; then
    gpu=cu128
  fi
fi
if [ -n "$gpu" ]; then
  echo "Installing page reading and GPU video dubbing ($gpu). OmniVoice and Whisper add about 6.4 GB before libraries."
else
  echo "Installing the CPU page reader (Russian and English). New video dubs require a supported CUDA or ROCm GPU."
fi

echo "== Page reader and local Russian/English speech models"
if [ ! -x .venv/bin/python ]; then uv venv --python 3.12 .venv; fi
uv pip install --python .venv/bin/python --torch-backend cpu -r requirements-server.txt
# Use Silero's own model catalogue and destination, the same ones the local server reads.
# Download the accent dictionaries at install time too so reading text works offline afterwards.
(cd ru && ../.venv/bin/python - <<'PY'
from silero import silero_tts
from accent import load

for language, speaker in (("ru", "v5_ru"), ("en", "v3_en")):
    silero_tts(language=language, speaker=speaker)
load()
PY
)

if [ -n "$gpu" ]; then
  echo "== GPU worker and models"
  if [ ! -x .venv-tts/bin/python ]; then uv venv --python 3.12 .venv-tts; fi
  uv pip install --python .venv-tts/bin/python --torch-backend "$gpu" \
    torch torchaudio -r requirements-gpu.txt
  .venv-tts/bin/python -c 'import sys, torch; sys.exit(0 if torch.cuda.is_available() else "GPU unavailable to PyTorch. Check the driver and rerun, or use sh install.sh --cpu.")'
  models=${VOICEON_MODELS:-$HOME/Models/tts}
  asr=${VOICEON_ASR_DIR:-$HOME/Models/asr/whisper-large-v3}
  .venv-tts/bin/python - "$models/OmniVoice" "$asr" <<'PY'
import json
import shutil
import sys
from pathlib import Path

from huggingface_hub import snapshot_download

engines = json.loads(Path("engines/catalog.json").read_text(encoding="utf-8"))["engines"]
voice = next(engine for engine in engines if engine["id"] == "omnivoice")
snapshot_download(voice["repo"], revision=voice["revision"], local_dir=sys.argv[1])
shutil.copytree("engines/licenses/omnivoice", Path(sys.argv[1]) / "VoiceOn-notices", dirs_exist_ok=True)
snapshot_download("openai/whisper-large-v3", local_dir=sys.argv[2],
                  allow_patterns=["model.safetensors", "*.json", "*.txt"])
PY
fi

if [ -n "$extension_id" ]; then sh native/install.sh "$extension_id"; else sh native/install.sh; fi
echo "VoiceOn is installed in $here"
echo "To start the server from this folder: .venv/bin/python server.py"
if [ -z "$extension_id" ]; then
  echo "In chrome://extensions, enable Developer mode and load the extension folder in this checkout."
fi
