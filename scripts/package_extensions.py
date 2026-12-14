#!/usr/bin/env python3
"""Build load-unpacked directories and reproducible store packages for the two products."""
import argparse
import fcntl
import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
VIDEO = ROOT / "extension"
READER = ROOT / "products/page-reader"
SHARED = ("ui.js", "popup-common.js", "popup.css", "offscreen-common.js",
          "background/companion.js", "background/platform.js", "background/session.js")
PRODUCTS = {"page-reader": READER, "voiceon": VIDEO}


def sources(product):
    source = PRODUCTS[product]
    common = ["manifest.json", "background.js", "popup.js", "popup.html", "offscreen.js",
              "offscreen.html", "NOTICE", "PRIVACY.md", "_locales/en/messages.json", "_locales/ru/messages.json",
              "icons/icon.svg", *(f"icons/icon{size}.png" for size in (16, 32, 48, 128))]
    if product == "page-reader":
        specific = ["background/reading.js", "content.css", "content.js", "lang.js",
                    "vendor/Readability.js", "vendor/README.md", "vendor/LICENSE-Readability.md", "vendor/Apache-2.0.txt"]
    else:
        specific = ["chatgpt.html", "chatgpt.css", "chatgpt.js", "_locales/uk/messages.json", "background/dubbing.js", "background/youtube.js", "captions.js", "dub.js", "dubmenu.js", "sync.js", "yt.js"]
    files = {name: source / name for name in common + specific}
    files.update({name: VIDEO / name for name in SHARED})
    files["LICENSE"] = ROOT / "LICENSE"
    return files


def public_sources(files, staging):
    """Assemble the public video extension without touching the installed personal copy."""
    files = dict(files)
    del files["_locales/ru/messages.json"]

    def rewrite(name, before, after):
        text = files[name].read_text()
        if text.count(before) != 1:
            raise ValueError(f"Review public language settings in {name}")
        path = staging / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text.replace(before, after))
        files[name] = path

    rewrite("popup.html", '<option value="ru" lang="ru">Русский</option>', "")
    rewrite("dubmenu.js", "['ru', 'en', 'uk']", "['en', 'uk']")
    rewrite("_locales/en/messages.json", "English, Russian or Ukrainian", "English or Ukrainian")
    rewrite("_locales/uk/messages.json", "англійською, російською або українською", "англійською або українською")
    rewrite("ui.js", "const locales = ['en', 'ru', 'uk']", "const locales = ['en', 'uk']")
    ui = files["ui.js"]
    lines = ui.read_text().splitlines()
    for i, line in enumerate(lines):
        if re.match(r"^    \w+: \[", line):
            key, values = line.split(": ", 1)
            en, _, uk = json.loads(values.removesuffix(","))
            if key.strip() == "synthesisHint":
                en = en.replace("English and Russian", "English")
                uk = uk.replace("англійської та російської", "англійської")
            lines[i] = key + ": " + json.dumps([en, uk], ensure_ascii=False) + ","
    ui.write_text("\n".join(lines) + "\n")
    return files


def build(product, output, *, public=False, store=False):
    files = sources(product)
    manifest = json.loads(files["manifest.json"].read_text())
    package = f"{product}-chromium-{manifest['version']}.zip"
    directory = output / product
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        staging = Path(tmp)
        if public and product == "voiceon":
            files = public_sources(files, staging / "sources")
            if store:
                manifest["version_name"] = manifest["version"] + " Store Public"
                path = staging / "manifest.json"
                path.write_text(json.dumps(manifest, indent=2) + "\n")
                files["manifest.json"] = path
        elif product == "voiceon":
            manifest.pop("version_name", None)
            personal = staging / "manifest.json"
            personal.write_text(json.dumps(manifest, indent=2) + "\n")
            files["manifest.json"] = personal
        with ZipFile(staging / package, "w") as archive:
            for name, source in sorted(files.items()):
                info = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                archive.writestr(info, source.read_bytes(), compress_type=ZIP_DEFLATED, compresslevel=9)
        # Identical rebuilds leave an extension that is in use untouched. Replace individual
        # files atomically and prune only files recorded by our previous build of this product.
        index = output / f".{product}-files.json"
        old_names = json.loads(index.read_text()) if index.exists() else []
        for name, source in sorted(files.items()):
            dest = directory / name
            if dest.exists() and dest.read_bytes() == source.read_bytes():
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            new_file = staging / "next"
            shutil.copyfile(source, new_file)
            os.replace(new_file, dest)
        for name in set(old_names) - files.keys():
            target = (directory / name).resolve()
            if target.is_relative_to(directory.resolve()):
                target.unlink(missing_ok=True)
        new_index = staging / "index"
        new_index.write_text(json.dumps(sorted(files)) + "\n")
        os.replace(new_index, index)
        os.replace(staging / package, output / package)
    print(f"{manifest['name']}: {directory}\n  {output / package}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product", choices=[*PRODUCTS, "both"], default="both")
    parser.add_argument("--output", type=Path, default=ROOT / "build/extensions")
    parser.add_argument("--public", action="store_true", help="Build EN/UK VoiceOn under public/ within output")
    parser.add_argument("--store", action="store_true", help="Caption-only VoiceOn package for Chrome Web Store")
    args = parser.parse_args()
    if args.store:
        args.public = True
        args.product = "voiceon"
        args.output = args.output / "store"
    dest = args.output.resolve() / ("public" if args.public else ".")
    dest.mkdir(parents=True, exist_ok=True)
    with (dest / ".packages.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for name in PRODUCTS if args.product == "both" else (args.product,):
            build(name, dest, public=args.public, store=args.store)
