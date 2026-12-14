#!/usr/bin/python3
"""First-run installer for the VoiceOn Chrome Web Store companion."""
import filecmp
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import threading
import tkinter as tk
from tkinter import ttk
import venv

SOURCE = Path(__file__).resolve().parent / "companion"
DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "voiceon-store"
STORE_ID = "hejfhhgofkjjkpjfendeadbpiccojkmp"
UK = os.environ.get("LC_ALL", "") or os.environ.get("LC_MESSAGES", "") or os.environ.get("LANG", "")


def label(en, uk):
    return uk if UK.startswith("uk") else en


def existing_host():
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    paths = set()
    for browser in ("google-chrome", "chromium"):
        manifest = config / browser / "NativeMessagingHosts/com.brainops.voiceon.json"
        if manifest.exists():
            paths.add(Path(json.loads(manifest.read_text())["path"]).resolve())
    return paths


def install(log):
    if os.geteuid() == 0:
        raise RuntimeError("Open VoiceOn Setup from your own desktop session.")
    app = DATA / "companion"
    hosts = existing_host() - {app.resolve() / "native/voiceon_host.py"}
    if hosts:
        # An existing Page Reader can share this host. Keep its executable and voices.
        if len(hosts) == 1:
            host = hosts.pop()
            checkout = host.parent.parent
            files = ("server.py", "voiceon/chatgpt.py", "voiceon/dubbing.py", "native/install.sh", "native/voiceon_host.py")
            model = Path(os.environ.get("VOICEON_MODELS") or Path.home() / "Models/tts") / "OmniVoice/model.safetensors"
            if (model.is_file() and host == checkout / files[-1] and all((checkout / f).is_file() and filecmp.cmp(
                    SOURCE / f, checkout / f, shallow=False) for f in files)
                    and (checkout / ".venv-tts/bin/python").exists() and (checkout / ".venv/bin/python").exists()):
                subprocess.run(["sh", "native/install.sh", STORE_ID], cwd=checkout, stdout=log, stderr=subprocess.STDOUT, check=True)
                (checkout / ".venv/voiceon-store-id").write_text(STORE_ID + "\n")
                return
        raise RuntimeError("Another VoiceOn or Page Reader companion is registered. Update that installation using the project guide: https://github.com/TheWhiteWater/VoiceOn#chrome-web-store")
    shutil.copytree(SOURCE, app, dirs_exist_ok=True)
    env = dict(os.environ)
    env["PATH"] = str(Path.home() / ".local/bin") + os.pathsep + env.get("PATH", os.defpath)
    if not shutil.which("uv", path=env["PATH"]):
        tools = DATA / "installer-tools"
        venv.EnvBuilder(with_pip=True).create(tools)
        subprocess.run([tools / "bin/python", "-m", "pip", "install", "--only-binary=:all:", "uv==0.11.13"],
                       stdout=log, stderr=subprocess.STDOUT, check=True)
        env["PATH"] = str(tools / "bin") + os.pathsep + env["PATH"]
    subprocess.run(["sh", "install.sh", "--product", "voiceon", "--extension-id", STORE_ID],
                   cwd=app, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)


def main():
    root = tk.Tk()
    root.title("VoiceOn Setup")
    frame = ttk.Frame(root, padding=24)
    frame.pack(fill="both", expand=True)
    message = tk.StringVar(value=label("Set up local narration for Chrome. You need a supported NVIDIA CUDA or AMD ROCm GPU. Setup downloads OmniVoice (about 3.3 GB) and GPU libraries.",
                                       "Налаштуйте локальне озвучення в Chrome. Потрібна сумісна відеокарта NVIDIA CUDA або AMD ROCm. Майстер завантажить OmniVoice (близько 3,3 ГБ) і бібліотеки GPU."))
    ttk.Label(frame, text="VoiceOn", font=("Sans", 22)).pack(anchor="w")
    ttk.Label(frame, textvariable=message, wraplength=490, justify="left").pack(anchor="w", pady=12)
    bar = ttk.Progressbar(frame, mode="indeterminate", length=490)
    bar.pack(fill="x")
    detail = tk.StringVar()
    ttk.Label(frame, textvariable=detail, wraplength=490).pack(anchor="w", pady=6)
    worker = None
    outcome = []
    log_path = DATA / "install.log"

    def work():
        try:
            DATA.mkdir(parents=True, exist_ok=True, mode=0o700)
            with (DATA / "setup.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with log_path.open("w") as log:
                    install(log)
            outcome.append(True)
        except BlockingIOError:
            outcome.append(label("Another setup is already running.", "Інший майстер уже працює."))
        except Exception as error:
            outcome.append(str(error))

    def poll():
        if worker.is_alive():
            if log_path.exists():
                with log_path.open("rb") as log:
                    log.seek(max(0, log.seek(0, 2) - 4096))
                    lines = log.read().decode(errors="replace").strip().splitlines()
                if lines:
                    detail.set(lines[-1][:180])
            root.after(500, poll)
            return
        bar.stop()
        root.protocol("WM_DELETE_WINDOW", root.destroy)
        if outcome == [True]:
            message.set(label("Ready. Open VoiceOn in Chrome, start the server and choose a captioned video.",
                              "Готово. Відкрийте VoiceOn у Chrome, запустіть сервер і виберіть відео із субтитрами."))
            detail.set("")
            action.configure(text=label("Close", "Закрити"), command=root.destroy, state="normal")
        else:
            message.set(label("Setup stopped. See the details below.", "Встановлення зупинено. Подробиці нижче."))
            detail.set(f"{outcome[0]}\n{log_path}")
            if log_path.exists():
                with log_path.open("rb") as stream:
                    stream.seek(max(0, stream.seek(0, 2) - 2048))
                    tail = stream.read().decode(errors="replace").strip().splitlines()
                if tail:
                    detail.set(detail.get() + "\n" + tail[-1][:240])
            action.configure(text=label("Try again", "Спробувати ще раз"), state="normal")

    def start():
        nonlocal worker
        outcome.clear()
        detail.set("")
        message.set(label("Installing the companion and downloading models…", "Встановлення програми та завантаження моделей…"))
        action.configure(state="disabled")
        bar.start()
        root.protocol("WM_DELETE_WINDOW", lambda: message.set(label("Setup is running. You can minimize this window.", "Встановлення триває. Це вікно можна згорнути.")))
        worker = threading.Thread(target=work)
        worker.start()
        root.after(400, poll)

    action = ttk.Button(frame, text=label("Set up VoiceOn", "Встановити VoiceOn"), command=start)
    action.pack(anchor="e", pady=8)
    root.mainloop()


if __name__ == "__main__":
    main()
