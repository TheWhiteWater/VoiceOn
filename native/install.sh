#!/bin/sh
# Register one or more store IDs or unpacked directories for the shared companion.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
exec python3 - "$here" "$@" <<'PY'
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile

native = Path(sys.argv[1])
options = sys.argv[2:]
if not options:
    built = native.parent / "build/extensions"
    folders = [built / name for name in ("page-reader", "voiceon") if (built / name / "manifest.json").is_file()]
    options = [word for folder in folders or [native.parent / "extension"] for word in ("--unpacked", str(folder))]
args = iter(options)
ids = set()
for value in args:
    if value == "--unpacked":
        folder = next(args, "")
        if not folder or not Path(folder).is_dir():
            sys.exit("Use --unpacked followed by an installed extension directory.")
        digest = hashlib.sha256(os.fsencode(Path(folder).resolve())).hexdigest()[:32]
        value = digest.translate(str.maketrans("0123456789abcdef", "abcdefghijklmnop"))
    if not re.fullmatch("[a-p]{32}", value):
        sys.exit("A Chrome extension ID contains exactly 32 letters from a to p.")
    ids.add(value)

host = native / "voiceon_host.py"
host.chmod(host.stat().st_mode | 0o100)
manifest = {"name": "com.brainops.voiceon", "description": "Starts the local speech companion",
            "path": str(host), "type": "stdio"}
origins = {f"chrome-extension://{value}/" for value in ids}
config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
for browser in ("google-chrome", "chromium"):
    directory = config / browser / "NativeMessagingHosts"
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / (manifest["name"] + ".json")
    with (directory / ".com.brainops.voiceon.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        existing = json.loads(destination.read_text()) if destination.exists() else {}
        known = {o for o in existing.get("allowed_origins", [])
                 if isinstance(o, str) and re.fullmatch(r"chrome-extension://[a-p]{32}/", o)}
        registered = dict(manifest, allowed_origins=sorted(known | origins))
        with tempfile.NamedTemporaryFile(mode="w", dir=directory, encoding="utf-8", delete=False) as stream:
            temporary = Path(stream.name)
            try:
                json.dump(registered, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                temporary.replace(destination)
            finally:
                temporary.unlink(missing_ok=True)
    print(f"Registered {destination} for {', '.join(sorted(ids))}")
PY
