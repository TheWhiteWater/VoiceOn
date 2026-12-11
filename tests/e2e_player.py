#!/usr/bin/env python3
"""Exercise the real extension audio player in Chromium. Requires Playwright, Chromium and ffmpeg.

    python tests/e2e_player.py                    # standalone, synthetic audio, offline
    python tests/e2e_player.py <job> <pieces>     # a finished dub on the local VoiceOn server

Use --chrome PATH or CHROMIUM_EXECUTABLE to select a Chromium binary, or install Playwright Chromium.
"""
import argparse
import json
import math
import os
import pathlib
import re
import subprocess
import tempfile
import urllib.error
import urllib.request

from playwright.sync_api import Error as BrowserError, sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[1]
EXT = ROOT / "extension"
DURATIONS = (23, 37, 29, 31) * 3


def generate_pieces(folder):
    edges = [0]
    for index, seconds in enumerate(DURATIONS):
        subprocess.run([
            "ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
            f"sine=frequency={300 + 40 * index}:sample_rate=24000:duration={seconds}",
            "-c:a", "flac", "-f", "mp4", "-movflags", "+empty_moov+frag_keyframe+default_base_moof",
            str(folder / f"{index}.mp4"),
        ], check=True, timeout=30)
        edges.append(edges[-1] + seconds)
    return edges


def live_timeline(base_url, job, count):
    try:
        with urllib.request.urlopen(f"{base_url}/dub/status?job={job}", timeout=5) as response:
            status = json.load(response)
    except urllib.error.HTTPError as error:
        # A restarted server can still serve the completed pieces from disk by job ID.
        folder = ROOT / "cache" / "dubs" / job
        if error.code != 404 or not (folder / "manifest.json").is_file():
            raise
        status = json.loads((folder / "manifest.json").read_text())
        status.update(state="ready", ready=[k for k in range(len(status["edges"]) - 1)
                                           if (folder / "pieces" / f"{k}.mp4").is_file()])
    if status.get("state") != "ready":
        raise ValueError(f"expected a finished dub, got state {status.get('state')!r}")
    if status.get("whole"):
        # Cached jobs advertise a single whole-file playback interval in /status. The original
        # boundaries are in their manifest. Some older dubs only have a whole WebM file.
        with urllib.request.urlopen(f"{base_url}/dub/manifest?job={job}", timeout=5) as response:
            status["edges"] = json.load(response)["edges"]
        try:
            with urllib.request.urlopen(f"{base_url}/dub/piece?job={job}&i=0", timeout=5) as response:
                if not response.read(1):
                    raise ValueError("empty first piece in the cached dub")
        except urllib.error.HTTPError as error:
            if error.code == 404:
                raise ValueError("this cached dub has no separately playable pieces") from error
            raise
        status["ready"] = list(range(len(status["edges"]) - 1))
    edges = status["edges"]
    if (len(edges) != count + 1 or edges[0] != 0 or not all(math.isfinite(t) for t in edges)
            or any(a >= b for a, b in zip(edges, edges[1:]))):
        raise ValueError(f"expected {count} pieces with increasing time boundaries, got {edges}")
    if sorted(status["ready"]) != list(range(count)):
        raise ValueError("the local server has not marked every requested piece ready")
    return edges, status["ready"]


# Bound individual player operations: the production player retries an unavailable piece until
# the viewer stops. A regression test should show which operation or media position failed.
PROBE = """async ({url, edges, ready, offline}) => {
  const errors = [];
  chrome.runtime.sendMessage = message => {
    if (['track-error', 'player-error'].includes(message.type)) errors.push(message.message);
    return Promise.resolve();
  };
  const check = (ok, message) => { if (!ok) throw Error(message); };
  const duration = edges.at(-1);
  const bounded = async (label, task) => {
    let timer;
    try {
      await Promise.race([task, new Promise((_, reject) => {
        timer = setTimeout(() => reject(Error([label + ' timed out', ...errors].join(': '))), 12000);
      })]);
    } finally { clearTimeout(timer); }
    check(!errors.length, label + ': ' + errors.join(', '));
    check(!dubAudio.error, label + ': ' + dubAudio.error?.message);
  };
  const fill = async () => { while (track?.busy) await track.busy; };
  const buffered = (from, to) => {
    const ranges = track.sb.buffered;
    for (let i = 0; i < ranges.length; i++)
      if (ranges.start(i) <= from + 0.05 && ranges.end(i) >= to - 0.05) return true;
    return false;
  };
  const seek = async pos => {
    trackSync({t: pos, paused: true});
    await bounded('seek to ' + pos, fill());
    // The first sync requests missing pieces. The next video tick now moves the audio element.
    trackSync({t: pos, paused: true});
  };
  const middle = k => (edges[k] + edges[k + 1]) / 2;
  await bounded('open MediaSource', trackOpen({base: url, volume: 1, pos: 0}));

  if (offline) {
    await bounded('first piece', trackMore({edges, ready: [0], final: false}));
    check(buffered(middle(0), middle(0)), 'the first published piece is missing');
    await seek(middle(1));
    check(!buffered(middle(1), middle(1)), 'unpublished audio was buffered');
    await window.publishRemaining();
  }
  await bounded('complete timeline', trackMore({edges, ready, final: true}));
  const last = edges.length - 2;
  let maxHeld = 0;
  for (let k = 0; k <= last; k++) {
    const pos = middle(k);
    await seek(pos);
    check(buffered(pos, Math.min(pos + 60, duration - 0.05)), 'incomplete audio buffer at ' + pos + 's');
    maxHeld = Math.max(maxHeld, track.have.size);
  }
  if (offline) {
    check(!buffered(middle(0), middle(0)), 'old audio was never evicted from MediaSource');
    check(maxHeld < ready.length, 'the entire timeline stayed resident');
  }
  // Check both directions after eviction; observe actual playback, as well as buffered bytes.
  let audioContext, analyser;
  if (offline) {
    audioContext = new AudioContext();
    analyser = audioContext.createAnalyser();
    analyser.smoothingTimeConstant = 0;
    audioContext.createMediaElementSource(dubAudio).connect(analyser).connect(audioContext.destination);
    await bounded('start audio analysis', audioContext.resume());
  }
  for (const k of [0, last, Math.floor(last / 2)]) {
    const pos = middle(k);
    await seek(pos);
    check(buffered(pos, pos), 'no audio after jumping to ' + pos + 's');
    const start = dubAudio.currentTime;
    check(Math.abs(start - pos) < 0.35, 'audio failed to seek to ' + pos + 's');
    trackSync({t: pos, paused: false});
    await bounded('play audio at ' + pos, new Promise(resolve => {
      const advance = () => {
        const advanced = dubAudio.currentTime > start + Math.min(0.12, (duration - start) / 2);
        if (advanced && (!dubAudio.paused || dubAudio.ended)) {
          dubAudio.removeEventListener('timeupdate', advance);
          resolve();
        }
      };
      dubAudio.addEventListener('timeupdate', advance);
    }));
    if (offline) {
      const bins = new Float32Array(analyser.frequencyBinCount);
      analyser.getFloatFrequencyData(bins);
      const peak = Math.max(...bins);
      const hz = bins.indexOf(peak) * audioContext.sampleRate / analyser.fftSize;
      check(peak > -45 && Math.abs(hz - (300 + 40 * k)) < 25,
            'missing or wrong tone in piece ' + k + ': peak ' + peak + ' dB at ' + hz + ' Hz');
    }
    dubAudio.pause();
  }
  if (audioContext) await bounded('close audio analysis', audioContext.close());
  return {pieces: ready.length, seconds: duration, maxHeld};
}"""


def exercise(args, scratch):
    offline = args.job is None
    base_url = f"http://127.0.0.1:{args.port}"
    if offline:
        edges = generate_pieces(scratch)
        ready = list(range(len(edges) - 1))
    else:
        edges, ready = live_timeline(base_url, args.job, args.pieces)
    piece_url = f"{base_url}/dub/piece?job={args.job or 'fixture'}"
    available = {0}
    requested = []
    premature = []

    def serve_piece(route):
        url = route.request.url
        if not url.startswith(piece_url + "&i="):
            route.abort()
            return
        index = int(url.rsplit("=", 1)[-1])
        requested.append(index)
        if offline and index not in available:
            premature.append(index)
            route.fulfill(status=404, body="piece is not ready")
        elif offline:
            route.fulfill(path=scratch / f"{index}.mp4", content_type="audio/mp4",
                          headers={"Access-Control-Allow-Origin": "*"})
        else:
            route.continue_()

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch_persistent_context(
            scratch / "profile", channel="chromium", headless=True,
            executable_path=args.chrome,
            args=[f"--disable-extensions-except={EXT}", f"--load-extension={EXT}", "--mute-audio",
                  "--autoplay-policy=no-user-gesture-required", "--disable-background-networking",
                  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"],
        )
        try:
            worker = browser.service_workers[0] if browser.service_workers else browser.wait_for_event("serviceworker")
            page = browser.new_page()
            page.route(re.compile(r"^https?://"), serve_piece)
            page.expose_function("publishRemaining", lambda: available.update(ready))
            page.goto(worker.url.rsplit("/", 1)[0] + "/offscreen.html")
            result = page.evaluate(PROBE, {"url": piece_url, "edges": edges, "ready": ready, "offline": offline})
            if premature:
                raise RuntimeError(f"player requested unpublished pieces {premature}")
            if offline and (set(requested) != set(ready) or requested.count(0) < 2):
                raise RuntimeError(f"expected all pieces and a refetch of evicted audio, got {requested}")
            return result
        finally:
            browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("job", nargs="?", help="16-character ID of a completed local dub")
    parser.add_argument("pieces", type=int, nargs="?", help="number of pieces for that dub")
    parser.add_argument("--port", type=int, default=3610, help="local VoiceOn server port (default 3610)")
    parser.add_argument("--chrome", default=os.environ.get("CHROMIUM_EXECUTABLE"),
                        help="Chromium executable (default: CHROMIUM_EXECUTABLE or Playwright Chromium)")
    args = parser.parse_args()
    if (args.job is None) != (args.pieces is None):
        parser.error("supply both job and pieces, or neither for the offline test")
    if args.job is not None and (not re.fullmatch("[0-9a-f]{16}", args.job) or args.pieces < 1):
        parser.error("expected a 16-character hexadecimal job ID and a positive number of pieces")
    try:
        with tempfile.TemporaryDirectory(prefix="voiceon-player-") as scratch:
            result = exercise(args, pathlib.Path(scratch))
    except (OSError, ValueError, KeyError, RuntimeError, BrowserError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Player test failed: {error}\n")
    print(("Offline" if args.job is None else "Local server"), "player passed:", result)


if __name__ == "__main__":
    main()
