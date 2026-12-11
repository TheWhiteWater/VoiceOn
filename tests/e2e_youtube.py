#!/usr/bin/env python3
"""End-to-end run of the installed extension in Chromium on a real YouTube video.
Needs the VoiceOn server on 127.0.0.1:3610 and Playwright's Chromium. Not part of the quick test run.

  <python with playwright> tests/e2e_youtube.py [video_id] [--lang en] [--voice "omnivoice:..."] [--jump 0]

What it checks, with timings:
  1. switched on, the video is held paused with a note on the player while the dub is made; YouTube's own play
     button is undone while waiting;
  2. once enough audio is available, VoiceOn plays the video itself;
  3. YouTube's button pauses and plays, the dub follows; YouTube's volume slider stays the person's;
  4. the tab reloaded: the video is remembered, the dub is on again and plays by itself;
  5. another tab in front pauses the video (focus; skipped where headless keeps the page visible);
  6. a jump into the part not voiced yet is held from its start; once 3 minutes from there are voiced the video is
     let go (headless YouTube never finishes loading the new place, so the dub is not heard there; --jump 0 skips);
  7. switching off leaves the video as it is, brings its sound back, and forgets the video.
"""
import argparse, json, pathlib, socket, sys, tempfile, time, urllib.request

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
EXT = ROOT / "extension"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video", nargs="?", default="Sj9OfSwJMPE")
    ap.add_argument("--lang", default="en")
    ap.add_argument("--voice", default="omnivoice:male, low pitch")
    ap.add_argument("--start", type=float, default=0.0, help="where the viewer starts (seconds)")
    ap.add_argument("--jump", type=float, default=1000.0, help="where the viewer jumps, not voiced yet")
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--chrome", default=next((str(c) for c in sorted(pathlib.Path.home().glob(".cache/ms-playwright/chromium-*/chrome-linux*/chrome"))), "/usr/bin/chromium"))
    a = ap.parse_args()
    t0 = time.time()
    say = lambda *m: print(f"[{time.time() - t0:6.1f}s]", *m, flush=True)
    fails = []

    def check(ok, what):
        say(("ok   " if ok else "FAIL ") + what)
        if not ok:
            fails.append(what)

    with socket.socket() as so:                      # a free port, to reach the offscreen player over the debug protocol
        so.bind(("127.0.0.1", 0)); port = so.getsockname()[1]
    with sync_playwright() as p, tempfile.TemporaryDirectory() as profile:
        ctx = p.chromium.launch_persistent_context(
            profile, headless=not a.headed, executable_path=a.chrome,
            args=[f"--disable-extensions-except={EXT}", f"--load-extension={EXT}", "--autoplay-policy=no-user-gesture-required",
                  "--mute-audio", f"--remote-debugging-port={port}"])
        sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker", timeout=15000)
        controls = ctx.new_page()
        controls.goto(sw.url.rsplit("/", 1)[0] + "/popup.html")
        controls.evaluate("prefs => chrome.runtime.sendMessage({type: 'dub-set', ...prefs})",
                          {"lang": a.lang, "voice": a.voice})
        page = ctx.new_page()

        def open_video():
            page.goto(f"https://www.youtube.com/watch?v={a.video}&t={int(a.start)}s", wait_until="domcontentloaded")
            for sel in ['button[aria-label*="Reject"]', 'button:has-text("Reject all")']:
                if page.locator(sel).count():
                    page.locator(sel).first.click()
            page.wait_for_selector("video.html5-main-video", timeout=30000)
            page.wait_for_function("() => !document.querySelector('#movie_player.ad-showing')", timeout=180000)

        open_video()
        page.evaluate("() => document.querySelector('video.html5-main-video').play().catch(() => {})")
        def state():
            return controls.evaluate("async () => (await chrome.runtime.sendMessage({type:'get-state'})).dub")
        video = lambda: page.evaluate("() => { const v = document.querySelector('video.html5-main-video'); "
                                      "const p = document.getElementById('movie_player'); "
                                      "return {paused: v.paused, t: v.currentTime, volume: v.volume, yt: p.getVolume(), d: v.duration}; }")
        note = lambda: page.evaluate("() => { const n = document.getElementById('voiceon-note'); "
                                     "return n && n.offsetParent !== null ? n.textContent : ''; }")
        yt_button = lambda: page.evaluate("() => document.getElementById('movie_player').querySelector('.ytp-play-button').click()")
        # The dub's own <audio> in the offscreen document: what the person hears, not only what the page reports.
        cdp, box = None, {}

        def dub_audio():
            nonlocal cdp
            if cdp is None:
                cdp = ctx.new_cdp_session(page)
                cdp.on("Target.receivedMessageFromTarget", lambda e: box.__setitem__("r", e["message"]))
            ts = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json"))
            o = [t for t in ts if t.get("url", "").endswith("/offscreen.html")]
            if not o:
                return {"why": "no offscreen document: " + ", ".join(t.get("type", "") + " " + t.get("url", "")[:50] for t in ts)}
            sid = cdp.send("Target.attachToTarget", {"targetId": o[0]["id"], "flatten": False})["sessionId"]
            box.pop("r", None)
            expr = ("JSON.stringify({paused: dubAudio.paused, t: dubAudio.currentTime, volume: dubAudio.volume, "
                    "muted: dubAudio.muted, error: dubAudio.error && dubAudio.error.message})")
            cdp.send("Target.sendMessageToTarget", {"sessionId": sid, "message": json.dumps(
                {"id": 1, "method": "Runtime.evaluate", "params": {"expression": expr, "returnByValue": True}})})
            for _ in range(50):
                if "r" in box:
                    break
                page.wait_for_timeout(100)
            cdp.send("Target.detachFromTarget", {"sessionId": sid})
            r = json.loads(box.get("r", "{}"))
            v = r.get("result", {}).get("result", {}).get("value")
            return json.loads(v) if v else {"why": str(r)[:300]}

        def remembered(tab_id):
            return controls.evaluate("""async ([tab, video]) => {
                const {dubTabs = {}} = await chrome.storage.session.get('dubTabs');
                return !!dubTabs[tab]?.[video];
            }""", [tab_id, a.video])

        def switch():
            page.wait_for_selector("#movie_player .voiceon-btn", timeout=20000, state="attached")
            page.hover("#movie_player")
            if not page.locator("#voiceon-panel").count():
                page.click("#movie_player .voiceon-btn")
            page.wait_for_selector("#voiceon-panel", timeout=5000)
            menu = page.get_by_role("dialog", name="VoiceOn voice-over")
            menu.get_by_role("switch", name="Voice-over", exact=True).click()

        def wait_playing(limit):
            end = time.time() + limit
            while time.time() < end:
                s = state()
                if s["status"] == "playing":
                    return s
                if s["stage"] == "error":
                    raise RuntimeError(s["note"] or "VoiceOn reported an error while preparing the dub")
                time.sleep(1)
            return None

        pos0 = video()["t"]
        switch()
        say(f"dub switched on at {pos0:.1f}s of {video()['d']:.0f}s")

        # 1. held while the dub is made, with a note; the person's play is undone
        time.sleep(3)
        s, v = state(), video()
        owner_tab = s["tabId"]
        check(s["on"] and remembered(owner_tab), "the enabled dub is remembered for this tab")
        if s["status"] == "waiting":
            check(v["paused"], "the video is held while the dub is made")
            check(bool(note()), f"the player says why: {note()!r}")
            yt_button(); time.sleep(2.5)
            check(video()["paused"] or state()["status"] == "playing", "YouTube's play while waiting is undone (unless the dub got ready)")
        else:
            check(s["status"] == "playing", f"the available dub starts playback ({s['status']})")

        # 2. plays by itself once there is enough audio ahead, including while later pieces are being made.
        started = wait_playing(900)
        check(started is not None, "the video plays by itself once enough is voiced")
        if not started:
            ctx.close(); sys.exit(1)
        say(f"started: {started['voiced']:.0f}s voiced, ahead {started['ahead']:.0f}s of {started['need']:.0f}s, server {started['stage']}")
        check(started["ahead"] >= started["need"] - 1, "it started with the whole buffer voiced ahead")
        check(started["voiced"] > 0, "playback has synthesized audio")
        v1 = video(); time.sleep(3); v2 = video()
        check(not v2["paused"] and v2["t"] > v1["t"] + 2, f"the video plays (t {v1['t']:.1f} -> {v2['t']:.1f})")
        a1 = dub_audio(); time.sleep(2); a2, v3 = dub_audio(), video()
        check("why" not in a1 and "why" not in a2 and not a2["paused"] and a2["t"] > a1["t"] + 1 and a2["volume"] > 0 and not a2["muted"]
              and not a2["error"] and abs(a2["t"] - v3["t"]) < 1, f"the dub is heard with the video (dub {a2}, video t {v3['t']:.1f})")
        vol0 = v2["yt"]

        # 3. YouTube's button and volume
        yt_button(); time.sleep(2.5)
        check(video()["paused"] and state()["status"] == "paused", "YouTube's button pauses the video and the dub")
        time.sleep(3)
        check(video()["paused"], "the paused video stays paused")
        yt_button(); time.sleep(2.5)
        check(not video()["paused"] and state()["status"] == "playing", "YouTube's button plays the video and the dub")
        page.evaluate("() => document.getElementById('movie_player').setVolume(40)")
        time.sleep(3)
        check(video()["yt"] == 40, f"YouTube's volume stays where the person put it ({video()['yt']})")
        page.evaluate(f"() => document.getElementById('movie_player').setVolume({vol0})")

        # 4. reload: remembered, the dub is on again
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("video.html5-main-video", timeout=30000)
        end = time.time() + 30
        while time.time() < end and not state()["on"]:
            time.sleep(1)
        check(state()["on"], "after the reload the video is remembered and the dub is on again")
        back = wait_playing(300)
        s, v = state(), video()
        check(back is not None, f"after the reload it plays by itself ({s['status']}, ahead {s['ahead']}/{s['need']}, "
                                f"note {s['note']!r}, video t {v['t']:.1f} paused {v['paused']}, "
                                f"visible {page.evaluate('document.visibilityState')})")

        # 5. focus: another tab in front pauses the video
        other = ctx.new_page(); other.goto("about:blank"); other.bring_to_front(); time.sleep(2)
        hidden = page.evaluate("document.visibilityState")
        if hidden == "hidden":
            check(video()["paused"], "another tab in front pauses the video")
        else:
            say("skip focus: headless Chromium keeps the page 'visible' with another tab in front")
        other.close(); page.bring_to_front()

        # 6. a jump into the part not voiced yet
        target = min(a.jump, video()["d"] - 240) if a.jump > 0 else None
        if target is not None and target > 0 and target > state()["ahead"] + video()["t"]:
            page.evaluate(f"() => document.getElementById('movie_player').seekTo({target}, true)")   # as YouTube's bar does
            time.sleep(3)
            s, v = state(), video()
            check(v["t"] >= target - 1 and v["paused"] and s["status"] == "waiting", f"the jump to {target:.0f}s is held there ({s['status']}, t {v['t']:.1f})")
            # headless YouTube never finishes loading the new place (no seeked), so the dub cannot be heard playing
            # there; what can be judged: once 3 minutes from it are voiced, VoiceOn lets the video go
            end = time.time() + 600
            while time.time() < end:
                s, v = state(), video()
                if s["ahead"] >= s["need"] - 1 and not v["paused"]:
                    break
                time.sleep(1)
            check(s["ahead"] >= s["need"] - 1 and not v["paused"], f"once 3 minutes from the jump are voiced the video is let go "
                                                                  f"(ahead {s['ahead']:.0f}/{s['need']:.0f}, paused {v['paused']}, t {v['t']:.1f})")

        # 7. off
        v0 = video()
        switch()
        time.sleep(2)
        s, v = state(), video()
        check(not s["on"], "switching off stops the dub")
        check(v["paused"] == v0["paused"], f"the video is left as it was (paused {v0['paused']} -> {v['paused']})")
        check(not remembered(owner_tab), "switching off forgets the video in its tab")
        page.screenshot(path=str(pathlib.Path(tempfile.gettempdir()) / "voiceon-e2e.png"))
        ctx.close()
    say("passed" if not fails else f"{len(fails)} failed: " + "; ".join(fails))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
