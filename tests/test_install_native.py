"""Exercise native/install.sh in a user's checkout and an empty, temporary home."""

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import struct
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
HOST_FILE = "com.brainops.voiceon.json"
STORE_ID = "abcdefghijklmnopabcdefghijklmnop"


@pytest.fixture
def install_dirs(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    checkout = tmp_path / 'VoiceOn "checkout"'
    (checkout / "extension").mkdir(parents=True)
    shutil.copytree(ROOT / "native", checkout / "native")
    return home, checkout


def install(home, checkout, *args):
    return subprocess.run(
        ["sh", "native/install.sh", *args],
        cwd=checkout,
        env={"PATH": os.defpath, "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config")},
        text=True,
        capture_output=True,
    )


def unpacked_id(checkout):
    hex_id = hashlib.sha256(os.fsencode(checkout / "extension")).hexdigest()[:32]
    return hex_id.translate(str.maketrans("0123456789abcdef", "abcdefghijklmnop"))


def assert_host(path, home, extension_id):
    manifest = json.loads(path.read_text(encoding="utf-8"))
    assert manifest["name"] + ".json" == HOST_FILE
    assert manifest["type"] == "stdio"
    assert manifest["allowed_origins"] == [f"chrome-extension://{extension_id}/"]
    executable = Path(manifest["path"])
    assert executable.is_absolute() and os.access(executable, os.X_OK)
    # Speak the native messaging protocol without asking it to start a service.
    probe = json.dumps({"cmd": "test-handshake"}).encode()
    frame = struct.pack("=I", len(probe)) + probe
    result = subprocess.run([executable], input=frame, capture_output=True, check=True, timeout=5,
                            env={"PATH": os.defpath, "HOME": str(home)})
    size, = struct.unpack("=I", result.stdout[:4])
    assert len(result.stdout[4:]) == size
    assert json.loads(result.stdout[4:]).get("ok") is False


@pytest.mark.parametrize("from_store", [False, True], ids=["unpacked", "store"])
def test_registers_the_installed_extension_in_each_browser(install_dirs, from_store):
    home, checkout = install_dirs
    profiles = [home / ".config" / browser for browser in ("google-chrome", "chromium")]
    for profile in profiles:
        profile.mkdir(parents=True)
    args = [STORE_ID] if from_store else []
    result = install(home, checkout, *args)
    assert result.returncode == 0, result.stderr
    for profile in profiles:
        assert_host(profile / "NativeMessagingHosts" / HOST_FILE, home,
                    STORE_ID if from_store else unpacked_id(checkout))


def test_first_install_registers_a_host_or_reports_failure(install_dirs):
    home, checkout = install_dirs
    result = install(home, checkout)
    registered = list((home / ".config").glob(f"*/NativeMessagingHosts/{HOST_FILE}"))
    if result.returncode != 0:
        assert (result.stderr + result.stdout).strip(), "Explain how to complete registration."
        return
    assert registered, "The helper installer reported success before any browser had a registered host."
    for host in registered:
        assert_host(host, home, unpacked_id(checkout))


def test_cannot_report_success_when_registration_fails(install_dirs):
    home, checkout = install_dirs
    profile = home / ".config" / "google-chrome"
    profile.mkdir(parents=True)
    (profile / "NativeMessagingHosts").write_text("existing user file", encoding="utf-8")
    result = install(home, checkout)
    assert result.returncode != 0
    assert (profile / "NativeMessagingHosts").read_text(encoding="utf-8") == "existing user file"


def test_typo_in_store_id_keeps_previous_registration(install_dirs):
    home, checkout = install_dirs
    assert install(home, checkout, STORE_ID).returncode == 0
    failure = install(home, checkout, STORE_ID[:-1])
    assert failure.returncode != 0
    assert_host(home / ".config/chromium/NativeMessagingHosts" / HOST_FILE, checkout, STORE_ID)


def test_native_launcher_supports_previous_and_new_environments(install_dirs, monkeypatch):
    home, checkout = install_dirs
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("VOICEON_PYTHON", raising=False)
    location = checkout / "native/voiceon_host.py"
    spec = importlib.util.spec_from_file_location("voiceon_test_host", location)
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    local = checkout / ".venv/bin/python"
    legacy = home / ".venvs/mv-voice/bin/python"
    assert host.PYTHON == local
    legacy.parent.mkdir(parents=True)
    legacy.symlink_to(sys.executable)
    assert host.server_python() == legacy
    local.parent.mkdir(parents=True)
    local.symlink_to(sys.executable)
    assert host.server_python() == local
    monkeypatch.setenv("VOICEON_PYTHON", str(legacy))
    assert host.server_python() == legacy


@pytest.mark.parametrize("gpu,options,torch_gpu,expected", [
    (False, [], False, []),
    (True, ["--cpu"], True, []),
    (True, ["--product", "page-reader"], True, []),
    (True, ["--product", "voiceon"], True, ["k2-fsa/OmniVoice"]),
    (True, [], True, ["k2-fsa/OmniVoice"]),
    ("rocm-prefix", [], True, ["k2-fsa/OmniVoice"]),
    (True, [], False, []),
])
def test_full_installer_prepares_requested_models_and_passes_store_identity(install_dirs, gpu, options, torch_gpu, expected):
    """Run install.sh, replacing only package acquisition, GPU detection and model downloads."""
    home, checkout = install_dirs
    shutil.copy2(ROOT / "install.sh", checkout / "install.sh")
    shutil.copytree(ROOT / "engines", checkout / "engines")
    tools = home / "bin"
    tools.mkdir()
    imports = home / "packages"
    imports.mkdir()
    (checkout / "ru").mkdir()
    log = home / "models"
    record = ("import os\ndef record(text):\n"
              "    assert os.environ['HF_HUB_DISABLE_TELEMETRY'] == '1'\n"
              "    with open(os.environ['MODEL_LOG'], 'a') as f: print(text, file=f)\n")
    (imports / "silero.py").write_text(record + "def silero_tts(language, speaker): record(speaker)\n")
    (imports / "accent.py").write_text(record + "def load(): record('RUAccent')\n")
    (imports / "torch.py").write_text(f"class cuda:\n    @staticmethod\n    def is_available(): return {torch_gpu}\n")
    (imports / "huggingface_hub.py").write_text(
        record + "def snapshot_download(repo, *, local_dir=None, revision=None, allow_patterns=None):\n"
                 "    record(f'{repo}@{revision}' if revision else repo)\n"
    )
    for name, body in {
        "uv": 'if [ "$1" = venv ]; then mkdir -p "$4/bin"; ln -s "$TEST_PYTHON" "$4/bin/python"; fi',
        "ffmpeg": "exit 0", "rocminfo": "exit 1",
        "nvidia-smi": "echo 'GPU 0: example'" if gpu is True else "exit 1",
    }.items():
        path = tools / name
        path.write_text("#!/bin/sh\nset -eu\n" + body + "\n")
        path.chmod(0o755)
    rocm_dir = home / "rocm"
    if gpu == "rocm-prefix":
        (tools / "rocminfo").unlink()
        probe = rocm_dir / "bin/rocminfo"
        probe.parent.mkdir(parents=True)
        probe.write_text("#!/bin/sh\necho 'Name: gfx1100'\n")
        probe.chmod(0o755)
    result = subprocess.run(
        ["sh", "install.sh", *options, "--extension-id", STORE_ID], cwd=checkout, capture_output=True, text=True,
        env={"HOME": str(home), "PATH": str(tools) + os.pathsep + os.defpath, "MODEL_LOG": str(log), "ROCM_PATH": str(rocm_dir),
             "PYTHONDONTWRITEBYTECODE": "1", "TEST_PYTHON": sys.executable, "PYTHONPATH": str(imports)},
    )
    notices = home / "Models/tts/OmniVoice/VoiceOn-notices"
    if expected:
        engines = json.loads((checkout / "engines/catalog.json").read_text())["engines"]
        voice = next(engine for engine in engines if engine["id"] == "omnivoice")
        assert voice["commercial"] is False
        assert re.fullmatch(r"[0-9a-f]{40}", voice["revision"])
        expected = [f"{expected[0]}@{voice['revision']}", *expected[1:]]
        for name in ("NOTICE", "BOSON-HIGGS-AUDIO-2.txt", "META-LLAMA-3.txt"):
            assert (notices / name).read_bytes() == (ROOT / "engines/licenses/omnivoice" / name).read_bytes()
    else:
        assert not notices.exists()
    video_only = "voiceon" in options
    assert (checkout / ".venv/voiceon-only").exists() == video_only
    reader = [] if video_only else ["v5_ru", "v3_en", "RUAccent"]
    assert log.read_text().splitlines() == reader + expected
    if gpu and not torch_gpu and "--cpu" not in options:
        assert result.returncode != 0
        assert "--cpu" in result.stderr
        return
    assert result.returncode == 0, result.stdout + result.stderr
    assert (checkout / ".venv-tts").exists() == bool(expected)
    assert_host(home / ".config/chromium/NativeMessagingHosts" / HOST_FILE, checkout, STORE_ID)

    if "voiceon" in options:
        assert (checkout / ".venv/voiceon-store-id").read_text().strip() == STORE_ID


def test_two_products_keep_registration_in_either_order_and_on_parallel_reinstall(install_dirs):
    from concurrent.futures import ThreadPoolExecutor
    home, checkout = install_dirs
    reader_id = "p" * 32
    for order in [(reader_id, STORE_ID), (STORE_ID, reader_id)]:
        with ThreadPoolExecutor(max_workers=2) as pool:
            runs = [pool.submit(install, home, checkout, value) for value in order]
            for run in runs:
                assert run.result().returncode == 0
        for browser in ("google-chrome", "chromium"):
            file = home / ".config" / browser / "NativeMessagingHosts" / HOST_FILE
            data = json.loads(file.read_text())
            assert set(data["allowed_origins"]) == {f"chrome-extension://{value}/" for value in order}


def test_two_native_start_requests_launch_only_one_loading_server(install_dirs):
    from concurrent.futures import ThreadPoolExecutor
    import socket
    home, checkout = install_dirs
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    # A deliberately slow startup, with no socket yet, makes the race observable.
    (checkout / "server.py").write_text("import time\ntime.sleep(1)\n")
    body = json.dumps({"cmd": "start"}).encode()
    frame = struct.pack("=I", len(body)) + body
    def invoke(_):
        proc = subprocess.run([sys.executable, checkout / "native/voiceon_host.py"], input=frame,
                              env={"HOME": str(home), "VOICEON_PYTHON": sys.executable, "VOICEON_PORT": str(port)},
                              capture_output=True, check=True)
        return json.loads(proc.stdout[4:])
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(invoke, range(2)))
    assert all(r["ok"] for r in responses)
    assert sorted(r["started"] for r in responses) == [False, True]
