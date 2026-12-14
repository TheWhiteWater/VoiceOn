#!/bin/sh
# Install VoiceOn in this checkout. Run "sh install.sh --help" for the supported modes.
set -eu
export HF_HUB_DISABLE_TELEMETRY=1
CDPATH= cd -- "$(dirname -- "$0")"
here=$(pwd -P)

usage() {
  echo "Usage: sh install.sh [--product page-reader|voiceon|both] [--cpu] [--extension-id ID]"
  echo "  --product          Install Page Reader for pages, VoiceOn for YouTube, or both together."
  echo "  --cpu              Install the Russian/English page reader without GPU packages or video models."
  echo "  --extension-id ID  Register a Chrome Web Store installation instead of the local extension folder."
}

product=auto
cpu_only=false
extension_id=
while [ "$#" -gt 0 ]; do
  case "$1" in
    --product)
      if [ "$#" -lt 2 ]; then usage >&2; exit 2; fi
      product=$2
      case "$product" in page-reader|voiceon|both) ;; *) usage >&2; exit 2 ;; esac
      shift ;;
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

if [ "$product" = page-reader ]; then cpu_only=true; fi
if [ "$cpu_only" = true ] && { [ "$product" = voiceon ] || [ "$product" = both ]; }; then
  echo "VoiceOn needs a supported GPU. Use --product page-reader for CPU reading." >&2
  exit 2
fi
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
if [ "$product" = auto ]; then
  if [ -n "$gpu" ]; then product=both; else product=page-reader; fi
fi
if [ -z "$gpu" ] && [ "$product" != page-reader ]; then
  echo "VoiceOn needs a supported NVIDIA CUDA or AMD ROCm GPU. To install Page Reader, run sh install.sh --product page-reader." >&2
  exit 1
fi

echo "== Local companion"
if [ ! -x .venv/bin/python ]; then uv venv --python 3.12 .venv; fi
if [ "$product" = voiceon ]; then
  uv pip install --python .venv/bin/python -r requirements-video.txt
  # Preserve Page Reader installed by an earlier combined or separate installation.
  if [ ! -f .venv/page-reader ] && ! ls .venv/lib/python*/site-packages/silero/model/v5_ru.pt >/dev/null 2>&1; then
    touch .venv/voiceon-only
  fi
else
  echo "== Page Reader and its English and Russian models"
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
  touch .venv/page-reader
  rm -f .venv/voiceon-only
fi

if [ -n "$gpu" ]; then
  echo "== GPU worker and models"
  if [ ! -x .venv-tts/bin/python ]; then uv venv --python 3.12 .venv-tts; fi
  set -- torch torchaudio
  if [ "$product" = voiceon ] && [ -n "$extension_id" ]; then
    if [ "$gpu" = rocm7.2 ]; then
      set -- 'torch==2.13.0+rocm7.2' 'torchaudio==2.11.0+rocm7.2'
    fi
    set -- "$@" 'omnivoice==0.2.1' 'transformers==5.26.0'
  fi
  uv pip install --python .venv-tts/bin/python --torch-backend "$gpu" "$@" -r requirements-gpu.txt
  .venv-tts/bin/python -c 'import sys, torch; sys.exit(0 if torch.cuda.is_available() else "GPU unavailable to PyTorch. Check the driver and rerun, or use sh install.sh --cpu.")'
  mkdir -p .venv-tts/qwen-uk
  # Qwen3 Ukrainian requires Transformers 4.57 alongside OmniVoice and Whisper.
  uv pip install --python .venv-tts/bin/python --target .venv-tts/qwen-uk --no-deps \
    qwen-tts==0.1.1 transformers==4.57.3 tokenizers==0.22.2 huggingface-hub==0.36.2 \
    accelerate==1.12.0 sox onnxruntime requests charset-normalizer urllib3 certifi idna protobuf flatbuffers
  models=${VOICEON_MODELS:-$HOME/Models/tts}
  .venv-tts/bin/python - "$models/OmniVoice" <<'PY'
import json
import shutil
import sys
from pathlib import Path

from huggingface_hub import snapshot_download

engines = json.loads(Path("engines/catalog.json").read_text(encoding="utf-8"))["engines"]
voice = next(engine for engine in engines if engine["id"] == "omnivoice")
snapshot_download(voice["repo"], revision=voice["revision"], local_dir=sys.argv[1])
shutil.copytree("engines/licenses/omnivoice", Path(sys.argv[1]) / "VoiceOn-notices", dirs_exist_ok=True)

PY
fi

if [ -n "$extension_id" ]; then
  sh native/install.sh "$extension_id"
  if [ "$product" = voiceon ]; then
    printf '%s\n' "$extension_id" > .venv/voiceon-store-id
  fi
else
  builds="$here/build/extensions"
  if [ "$product" = voiceon ]; then
    python3 scripts/package_extensions.py --product voiceon --public
    builds="$builds/public"
  else
    python3 scripts/package_extensions.py --product "$product"
  fi
  case "$product" in
    page-reader|voiceon) sh native/install.sh --unpacked "$builds/$product" ;;
    both) sh native/install.sh --unpacked "$builds/page-reader" --unpacked "$builds/voiceon" ;;
  esac
  echo "In chrome://extensions enable Developer mode and use Load unpacked for the product folder(s) printed above."
fi
echo "Companion installed in $here"
echo "To start the server from this folder: .venv/bin/python server.py"
