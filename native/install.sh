#!/bin/sh
# Register the helper for an unpacked VoiceOn installation or its Chrome Web Store ID.
# Usage: sh native/install.sh [extension-id]
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
exec python3 - "$here" "$@" <<'PY'
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile

native = Path(sys.argv[1])
if len(sys.argv) > 3:
    sys.exit("Usage: sh native/install.sh [extension-id]")
if len(sys.argv) == 3:
    extension_id = sys.argv[2]
    if not re.fullmatch("[a-p]{32}", extension_id):
        sys.exit("The Chrome extension ID must contain exactly 32 letters from a to p.")
else:
    extension = (native.parent / "extension").resolve(strict=True)
    digest = hashlib.sha256(os.fsencode(extension)).hexdigest()[:32]
    extension_id = digest.translate(str.maketrans("0123456789abcdef", "abcdefghijklmnop"))

host = native / "voiceon_host.py"
host.chmod(host.stat().st_mode | 0o100)
manifest = {
    "name": "com.brainops.voiceon",
    "description": "Starts the VoiceOn speech server",
    "path": str(host),
    "type": "stdio",
    "allowed_origins": [f"chrome-extension://{extension_id}/"],
}
config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
for browser in ("google-chrome", "chromium"):
    directory = config / browser / "NativeMessagingHosts"
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / (manifest["name"] + ".json")
    with tempfile.NamedTemporaryFile(mode="w", dir=directory, encoding="utf-8", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(manifest, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)
    print(f"Registered {destination} for extension {extension_id}")
PY
