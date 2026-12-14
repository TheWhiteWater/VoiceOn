#!/bin/sh
# Build from a committed VoiceOn checkout, including only tracked runtime files.
set -eu
cd "$(dirname "$0")/../.."
root=$(pwd)
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
package="$stage/root"
share="$package/usr/share/voiceon-setup"
mkdir -p "$share/companion" "$package/DEBIAN" "$package/usr/share/applications" "$root/build/installer"
version=$(python3 -c 'import json; print(json.load(open("extension/manifest.json"))["version"])')
git archive HEAD -o "$stage/runtime.tar" -- ':(top,glob)*.py' install.sh native ru voiceon worker 'requirements-*.txt' LICENSE extension engines test.html
tar -xf "$stage/runtime.tar" -C "$share/companion" --exclude=tests --exclude=bench --exclude=packaging --exclude=scripts --exclude=mcp_server --exclude=products
install -m 755 packaging/linux/setup.py "$share/setup.py"
cat > "$package/DEBIAN/control" <<EOF
Package: voiceon-setup
Version: $version-1
Architecture: amd64
Maintainer: TheWhiteWater <46000403+TheWhiteWater@users.noreply.github.com>
Depends: python3 (>= 3.8), python3-tk, python3-venv, ffmpeg, ca-certificates
Description: Set up local YouTube narration for VoiceOn
 Graphical per-user setup for English and Ukrainian narration in Chrome.
EOF
cat > "$package/usr/share/applications/voiceon-setup.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=VoiceOn Setup
Name[uk]=Встановлення VoiceOn
Comment=Set up local narration for Chrome
Exec=/usr/bin/python3 /usr/share/voiceon-setup/setup.py
Icon=/usr/share/voiceon-setup/companion/extension/icons/icon128.png
Terminal=false
Categories=AudioVideo;
EOF
export SOURCE_DATE_EPOCH=$(git log -1 --format=%ct -- install.sh packaging extension/manifest.json)
dpkg-deb --root-owner-group --build "$package" "$root/build/installer/voiceon-setup_${version}-1_amd64.deb"
