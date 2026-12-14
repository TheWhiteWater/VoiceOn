"""Installable ZIPs have different identities, permissions, UI and executable entry points."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def test_independent_packages_are_reproducible_and_match_their_unpacked_folders(tmp_path):
    def build():
        subprocess.run([sys.executable, ROOT / "scripts/package_extensions.py", "--output", tmp_path], check=True)
        return {z.name: sha256(z.read_bytes()).digest() for z in tmp_path.glob("*.zip")}

    first = build()
    assert len(first) == 2 and build() == first
    for slug, title in [("page-reader", "Page Reader"), ("voiceon", "VoiceOn")]:
        folder = tmp_path / slug
        manifest = json.loads((folder / "manifest.json").read_text())
        archive = tmp_path / f"{slug}-chromium-{manifest['version']}.zip"
        with ZipFile(archive) as package:
            assert package.testzip() is None
            assert {path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file()} == set(package.namelist())
            assert all(package.read(name) == (folder / name).read_bytes() for name in package.namelist())
            assert {"LICENSE", "NOTICE", "PRIVACY.md"} <= set(package.namelist())
            assert manifest["name"] == title and manifest["default_locale"] == "en"
            html = (folder / "popup.html").read_text()
            worker = (folder / manifest["background"]["service_worker"]).read_text()
            imports = re.search(r"importScripts\((.*?)\);", worker, re.S)[1]
            paths = re.findall(r"'([^']+\.js)'", imports) + re.findall(r'<script src="([^"]+)"', html)
            assert all((folder / path).is_file() for path in paths)
            assert "http://127.0.0.1:3610/*" in manifest["host_permissions"]
            if slug == "page-reader":
                assert manifest["host_permissions"] == ["http://127.0.0.1:3610/*"]
                assert not manifest.get("content_scripts")
                assert {"contextMenus", "activeTab"} <= set(manifest["permissions"])
                assert 'id="read-selection"' in html and 'id="tr-kind"' not in html
                assert "yt.js" not in package.namelist() and "background/dubbing.js" not in package.namelist()
            else:
                assert manifest["content_scripts"][0]["matches"] == ["https://www.youtube.com/*"]
                assert "contextMenus" not in manifest["permissions"] and "activeTab" not in manifest["permissions"]
                assert 'id="tr-kind"' in html and 'id="play"' not in html
                assert "vendor/Readability.js" not in package.namelist() and "content.js" not in package.namelist()
