"""The disk cache of dubs (cache/dubs/<key>/): a size limit the person sets in the extension's popup, kept in the
same config file as the translator. When the cache is over it, the dubs used longest ago are erased first; a dub in
progress is never erased (docs/spec/video-dub.md, version 7, point 9). "Used" is the dub directory's mtime: it is
touched whenever the dub is switched on."""
import bisect
import json
import sys
import os
import pathlib
import shutil
import stat
import time

import caption_language
import configfile

DEFAULT_GB = 5
GB = 1024 ** 3


def limit_gb(cfg):
    v = configfile.read(cfg).get("dub_cache_gb")
    return v if isinstance(v, (int, float)) and 0 < v <= 1000 else DEFAULT_GB


def store_limit(data, gb):
    if not isinstance(gb, (int, float)) or isinstance(gb, bool) or not 0 < gb <= 1000:
        raise ValueError("dub_cache_gb must be a number of gigabytes above 0, up to 1000")
    data["dub_cache_gb"] = gb


def save_limit(gb, cfg):
    with configfile.edit(cfg) as data:
        store_limit(data, gb)


def _size(d):
    total = 0
    for path in pathlib.Path(d).rglob("*"):
        try:
            info = path.stat()
        except FileNotFoundError:  # a renderer or another cache request removed the file
            continue
        if stat.S_ISREG(info.st_mode):
            total += info.st_size
    return total


def used(root):
    root = pathlib.Path(root)
    return sum(_size(d) for d in root.iterdir() if d.is_dir()) if root.is_dir() else 0


def touch(d):
    d = pathlib.Path(d)
    if d.is_dir():
        now = time.time()
        os.utime(d, (now, now))


def trim(root, limit, keep=()):
    """Erase whole dubs, the least recently used first, until the cache is within `limit` bytes. Dubs whose key is
    in `keep` stay. Returns the keys erased."""
    root = pathlib.Path(root)
    if not root.is_dir():
        return []
    dubs = sorted((d for d in root.iterdir() if d.is_dir()), key=lambda d: d.stat().st_mtime)
    sizes = {d.name: _size(d) for d in dubs}
    total, gone = sum(sizes.values()), []
    for d in dubs:
        if total <= limit:
            break
        if d.name in keep:
            continue
        try:
            shutil.rmtree(d)
        except OSError:
            if d.exists():
                # A partial deletion frees only the bytes actually removed.
                total += _size(d) - sizes[d.name]
                continue
        total -= sizes[d.name]
        gone.append(d.name)
    return gone


def made_voice(root, video, lang):
    """The voice of the finished dub of `video` in `lang` used last, or None (0.19.2: the extension put in again has
    forgotten the person's voice; a dub made before is taken, not made again in the default voice)."""
    best = None
    for d in pathlib.Path(root).iterdir() if pathlib.Path(root).is_dir() else []:
        m = read_manifest(d)
        if not m or m.get("video") != video or m.get("lang") != lang or not isinstance(m.get("voice"), str):
            continue
        if not m["voice"] or broken(m):
            continue
        edges = m.get("edges") or []
        whole = (d / "track.webm").exists() or (len(edges) > 1 and all(
            (d / "pieces" / f"{k}.mp4").exists() for k in range(len(edges) - 1)))
        if whole:
            try:
                used = d.stat().st_mtime
            except FileNotFoundError:       # evicted while checking the files
                continue
            if best is None or used > best[0]:
                best = (used, m["voice"])
    return best[1] if best else None


EARLY = 1.0          # seconds before its caption a phrase may not start (0.19.6); 0.18 put them up to 41 s before


def read_manifest(folder):
    try:
        value = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def broken(manifest):
    """Why a finished dub must not be played (docs/spec/video-dub.md, «Маршруты», rule 5), or None. Two faults were
    kept as good dubs: the original text voiced as the translation (the translator was down), and phrases placed
    before their time (0.18). Such a dub is made again under the same key."""
    def seconds(value):
        return type(value) in (float, int) and 0 <= value <= sys.float_info.max

    if not isinstance(manifest, dict) or manifest.get("state", "ready") not in ("ready", "partial"):
        return "unfinished dub"
    phrases = manifest.get("phrases")
    if not isinstance(phrases, list) or not phrases:
        return "no voiced phrases"
    for p in phrases:
        if not isinstance(p, dict) or not isinstance(p.get("text"), str) or not p["text"].strip():
            return "invalid voiced phrase"
        if not seconds(p.get("start")) or not seconds(p.get("duration")) or not p["duration"]:
            return "invalid phrase time"
        if "caption_start" in p and not seconds(p["caption_start"]):
            return "invalid caption time"
    captions = manifest.get("captions", {})
    if not isinstance(captions, dict) or not isinstance(captions.get("language", ""), str):
        return "invalid caption language"
    total = manifest.get("total", len(phrases))
    partial = manifest.get("state") == "partial"
    if type(total) is not int or (partial and total <= len(phrases)) or (not partial and total != len(phrases)):
        return "incomplete phrase count"
    edges = manifest.get("edges")
    if edges is not None:
        if (not isinstance(edges, list) or len(edges) < 2
                or not all(seconds(x) for x in edges)
                or any(a >= b for a, b in zip(edges, edges[1:]))):
            return "invalid piece boundaries"
        holds = manifest.get("holds", {})
        keys = {str(i) for i in range(len(edges) - 1)}
        if not isinstance(holds, dict) or any(key not in keys or not seconds(v) for key, v in holds.items()):
            return "invalid piece holds"
        if partial and (not isinstance(manifest.get("skipped"), list) or not manifest["skipped"] or
                        any(type(i) is not int or not 0 <= i < len(edges) - 1 for i in manifest["skipped"])):
            return "invalid list of unvoiced pieces"
        if not partial and all("caption_start" in p for p in phrases):
            # Legacy releases saved a skipped segment as silence. By construction every
            # original segment starts at a caption (the first may have leading silence).
            times = [p["caption_start"] for p in phrases]
            times.sort()
            for a, b in zip(edges, edges[1:]):
                i = bisect.bisect_left(times, a - .001)
                if i == len(times) or times[i] >= b - .001:
                    return "piece has no voiced phrases"
    target = manifest.get("lang")
    if target and (actual := caption_language.mismatch([p["text"] for p in phrases], target)):
        return f"spoken text is {actual}, expected {target}"
    source = captions.get("language", "").split("-")[0]
    if source and source != manifest.get("lang"):
        told = [p for p in phrases if p.get("original")]
        same = sum(p.get("text") == p["original"] for p in told)
        if told and same * 2 >= len(told):
            return f"the original text was voiced as the translation ({same} of {len(told)} phrases)"
    early = sum(1 for p in phrases if "caption_start" in p and p.get("start", 0) < p["caption_start"] - EARLY)
    if early:
        return f"{early} phrases start before their time"
    return None
