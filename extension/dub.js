// VoiceOn video dubbing in the YouTube page (docs/spec/video-dub.md, version 7). While the dub is on this script
// holds the video: it plays only with a continuous reserve in one stretch from the playhead (dubGate, sync.js, given here
// through setReady), else it is paused with a note on the player ("Ждём озвучку: озвучено 1:20 из 3:00") and goes on
// by itself once they are. A play pressed while waiting is undone; a pause of the person is theirs (no waiting, no
// play by us). A hidden tab pauses the video (focus). Ads are left alone. It reports the video's position, speed and
// state; background.js keeps the dub track at the same place. YouTube's volume slider stays the person's: the
// video's own sound is lowered through Web Audio, and only where the dub is voiced. Injected on demand; background
// calls window.__voiceOnDub.<fn> through executeScript, there is no message listener here.
(() => {
  const VERSION = chrome.runtime.getManifest().version;
  const prev = window.__voiceOnDub;
  if (prev?.alive() && prev.version === VERSION) return;
  try { prev?.stop?.(); } catch {}

  const START_AHEAD = 180;   // as in sync.js
  let duck = 0.2;            // the original sound while dubbing, as a share of what it was (the panel sets it)
  const TICK = 500;          // ms between position reports

  let video = null, timer = null, nativeVolume = 1, appliedVolume = null;
  let film = '', epoch = null, filmTime = 0, adObserver = null, wasAd = false;
  let on = false, waiting = false;                     // the dub holds the video; it waits for its dub now
  let voiceCost = null;
  let edges = [], voiced = new Set(), final = false;   // pieces of the track (seconds) and those made
  // 0.17 («Стыки»): the piece whose end the video waits at while the player finishes its voice, or -1
  let holding = -1;
  let offerTranslator = false;
  let note = '', noteEl = null;                        // what the player says while waiting
  const expect = { play: 0, pause: 0 };                // our own play() and pause(), told apart from the person's
  let phrases = [], subs = null, shown = -1;           // translated subtitles over the video (from the dub's manifest)
  let subsOn = true;                                   // the person may switch them off: long lines cover the picture
  const SUBS_CSS = 'position:absolute;left:50%;bottom:13%;transform:translateX(-50%);max-width:82%;z-index:60;' +
    'pointer-events:none;background:rgba(8,8,8,.78);color:#fff;border-radius:4px;padding:4px 12px;text-align:center;' +
    'font:500 clamp(14px,2.1vw,26px)/1.35 Roboto,Arial,sans-serif;text-wrap:balance;';
  const NOTE_CSS = 'position:absolute;left:50%;top:14%;transform:translateX(-50%);max-width:86%;z-index:61;' +
    'pointer-events:none;background:rgba(15,15,15,.86);color:#fff;border-radius:10px;padding:10px 18px;' +
    'text-align:center;font:500 clamp(14px,1.7vw,20px)/1.4 "YouTube Sans",Roboto,Arial,sans-serif;' +
    'box-shadow:0 2px 12px rgba(0,0,0,.4);';

  // an error in our subtitles goes to the error log (area subs), once per kind, and the video goes on
  const logged = new Set();
  function showSubs() {
    try { drawSubs(); } catch (e) {
      const m = String((e && e.stack) || e);
      if (!logged.has(m)) { logged.add(m); send({ type: 'log', area: 'subs', message: m }); }
    }
  }
  function drawSubs() {
    if (!subsOn || isAd()) { if (subs) subs.style.display = 'none'; shown = -1; return; }
    if (!video || !phrases.length) return;
    const t = video.currentTime;
    let i = -1;
    for (let k = 0; k < phrases.length && phrases[k].start <= t; k++) i = k;
    if (i >= 0 && t > phrases[i].start + phrases[i].duration + 0.4) i = -1;     // between phrases: nothing
    if (i === shown) return;
    shown = i;
    if (!subs || !subs.isConnected) {
      subs = document.createElement('div'); subs.id = 'voiceon-subs'; subs.style.cssText = SUBS_CSS;
      (player() || video.parentElement).appendChild(subs);
    }
    subs.textContent = i >= 0 ? phrases[i].text : '';
    subs.style.display = i >= 0 ? '' : 'none';
  }
  // After the extension is reloaded this script is cut off from it (and a new one, in a world of its own, cannot reach
  // it): it lets go of the video at once, or it would keep holding it and its duck stay on.
  const alive = () => { try { return !!chrome.runtime?.id; } catch { return false; } };
  const send = (msg) => { try { return chrome.runtime.sendMessage({ to: 'bg', ...msg }).catch(() => {}); } catch { stop(); return Promise.resolve(); } };
  const player = () => document.getElementById(ytPlayerId(location.pathname));   // 0.26: the Shorts player on a Short
  // 0.26: on a Short the page also keeps a hidden #movie_player with its own <video>: the video is the player's own
  const findVideo = () => player()?.querySelector('video')
    || document.querySelector('video.html5-main-video') || document.querySelector('video');
  const isAd = () => !!player()?.classList?.contains?.('ad-showing');
  const visible = () => document.visibilityState !== 'hidden';
  const byPerson = () => navigator.userActivation?.isActive ?? true;   // a click or a key just now
  const gateNow = () => dubGate({ edges, ready: [...voiced], final, cost: voiceCost, rate: video?.playbackRate || 1, t: video ? video.currentTime : 0 });

  function report() {
    if (!video) return;
    if (!alive()) { stop(); return; }
    if (ytVideoId(location) !== film) { onNavigate(); return; }
    const ad = isAd();
    if (!ad) filmTime = video.currentTime;
    lower();
    const g = ad ? {} : gateNow();
    send({ type: 'dub-sync', video: film, epoch, t: filmTime, rate: video.playbackRate, paused: video.paused || video.seeking,
      sent: Date.now(), waiting, ad, ahead: g.ahead, need: g.need, holding: holding >= 0,
      masterVolume: video.muted ? 0 : nativeVolume });
  }

  // ---- holding the video ------------------------------------------------------------------------------------
  function ourPause() { if (video && !video.paused) { expect.pause++; video.pause(); } }
  function ourPlay() {
    if (!video || !video.paused) return;
    expect.play++;
    const p = video.play();
    p?.catch?.(() => { expect.play = Math.max(0, expect.play - 1); });
  }
  function hold() { endSeam(); waiting = true; ourPause(); drawNote(); }

  // ---- the wait at a seam (0.17) -------------------------------------------------------------------------------
  // The player reached the end of piece k exactly and plays its hold: the video waits, put back on the seam (it
  // overshoots by the time the message takes), so the next piece starts with the video when the voice is done.
  let seekTo = null;                                 // where our own step back to the seam goes
  function seamHold(k, at) {
    if (!on || !video || waiting || video.paused || isAd()) return false;
    holding = k;
    ourPause();
    if (at != null && Math.abs(video.currentTime - at) < 0.5) { seekTo = at; video.currentTime = at; }
    report();
    return true;
  }
  const ourSeek = () => seekTo != null && Math.abs(video.currentTime - seekTo) < 0.01;
  // the voice at the seam finished (the player): the video goes on, unless something else holds it now
  function seamDone() {
    if (holding < 0) return false;
    holding = -1;
    if (on && !waiting && visible() && !isAd()) ourPlay();
    report();
    return true;
  }
  // a jump, the person's play, a hidden tab or a wait for the dub end the wait at the seam: its voice stops
  function endSeam() {
    if (holding < 0) return;
    holding = -1;
    send({ type: 'dub-hold-stop', video: film, epoch });
  }
  // waiting and voiced enough: go on (not in a hidden tab, not under an ad)
  function check() {
    if (!on || !video || isAd()) return;
    const g = gateNow();
    if (waiting) {
      if (g.ok && visible()) { waiting = false; ourPlay(); }
    } else if (!video.paused && !video.seeking && !g.here) hold();   // played into the part not voiced yet
    drawNote();
  }
  function onPlay() {
    if (expect.play > 0) { expect.play--; return report(); }
    endSeam();                                       // the person goes on before the voice at the seam finished
    if (on && !isAd()) {                             // the person (or YouTube) played it
      if (!gateNow().ok || !visible()) hold();       // not voiced enough: paused again, waiting
      else waiting = false;
    }
    drawNote(); report();
  }
  function onPause() {
    if (expect.pause > 0) expect.pause--;
    // the person's pause (a click or a key): theirs, no waiting. YouTube pausing the video itself (while it loads,
    // inside a jump) has no gesture behind it and does not end the waiting.
    else if (!video.seeking && byPerson()) waiting = false;
    drawNote(); report();
  }
  // a jump made while the video played (or waited to play) keeps it going: held where the reserve is insufficient
  // yet, even when YouTube paused it itself during the jump
  let playingAtSeek = false;
  function onSeeking() {
    if (isAd() || ourSeek()) return;                 // neither the ad nor our own step back to the seam
    playingAtSeek = playingAtSeek || waiting || holding >= 0 || !video.paused;   // several seeking events before one seeked
    endSeam();
    // held from the start of the jump: YouTube may take long to load the new place (seeked comes after it)
    if (on && !isAd() && playingAtSeek && !gateNow().ok) hold();
    drawNote(); report();
  }
  function onSeeked() {
    if (ourSeek()) { seekTo = null; return report(); }
    const was = playingAtSeek; playingAtSeek = false;
    if (on && !isAd()) {
      if (waiting) check();
      else if ((was || !video.paused) && !gateNow().ok) hold();   // a jump to where the reserve is insufficient
    }
    drawNote(); report();
  }
  function onVisibility() {                          // focus: a hidden tab does not play its dub
    if (!on || visible() || isAd()) return;
    endSeam(); waiting = false; ourPause(); drawNote(); report();
  }
  function onTime() { lower(); showSubs(); check(); }

  // ---- the note on the player ---------------------------------------------------------------------------------
  const clock = (t) => { t = Math.max(0, Math.floor(t)); const m = Math.floor(t / 60), h = Math.floor(m / 60);
    return h ? `${h}:${String(m % 60).padStart(2, '0')}:${String(t % 60).padStart(2, '0')}` : `${m}:${String(t % 60).padStart(2, '0')}`; };
  const { t } = VoiceOnUI;
  function noteText() {
    if (!on || !waiting || isAd()) return '';
    if (note) return note;
    if (edges.length < 2) return t('preparingDub');
    const g = gateNow();
    return t('buffered', { done: clock(Math.min(g.ahead, g.need)), total: clock(g.need || START_AHEAD) });
  }
  function drawNote() {
    const text = noteText();
    if (!text) { if (noteEl) noteEl.style.display = 'none'; return; }
    if (!noteEl || !noteEl.isConnected) {
      noteEl = document.createElement('div'); noteEl.id = 'voiceon-note'; noteEl.style.cssText = NOTE_CSS;
      noteEl.setAttribute?.('role', 'status');
      (player() || video?.parentElement)?.appendChild(noteEl);
    }
    noteEl.lang = VoiceOnUI.language;
    const actionLabel = offerTranslator ? t('changeTranslator') : '';
    if (noteEl.textContent !== text + actionLabel) {
      noteEl.textContent = text;
      if (actionLabel) {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = actionLabel;
        button.style.cssText = 'display:block;margin:8px auto 0;padding:6px 12px;border:0;border-radius:6px;background:#fff;color:#171717;font:inherit;cursor:pointer;pointer-events:auto';
        button.onclick = event => {
          event.stopPropagation();
          send({ type: 'open-settings' });
        };
        noteEl.appendChild(button);
      }
    }
    noteEl.style.display = '';
  }

  // ---- the video's own sound ----------------------------------------------------------------------------------
  // Through a gain of our own (Web Audio), so YouTube's slider stays the person's. A media element can be routed only
  // once, so the route is kept on the page. Without a running route, track our own writes to video.volume separately.
  const routes = (window.__voiceOnAudio ||= new WeakMap());
  let route = null;
  function routeOf(v) {
    if (routes.has(v)) return routes.get(v);
    try {
      const ctx = new AudioContext();
      const r = { ctx, gain: ctx.createGain() };
      ctx.resume().catch(() => {});
      r.ready = (ctx.state === 'running' ? Promise.resolve() : new Promise((ok) => ctx.addEventListener('statechange',
        () => ctx.state === 'running' && ok(), { once: false })))
        .then(() => { ctx.createMediaElementSource(v).connect(r.gain).connect(ctx.destination); r.on = true; });
      routes.set(v, r);
      return r;
    } catch { return null; }
  }
  const voicedAt = (t) => edges.some((e, k) => k + 1 < edges.length && t >= e && t < edges[k + 1] && voiced.has(k));
  function captureVolume() {
    if (appliedVolume == null || video.volume !== appliedVolume) nativeVolume = video.volume;
  }
  function lower() {
    if (!video) return;
    captureVolume();
    const ad = isAd();
    const want = !ad && voicedAt(video.currentTime) ? duck : 1;
    if (route?.on) {
      if (appliedVolume != null) { appliedVolume = null; video.volume = nativeVolume; }
      const gain = route.gain.gain, now = route.ctx.currentTime;
      if (ad) { gain.cancelScheduledValues(now); gain.value = 1; }
      else gain.setTargetAtTime(want, now, 0.05);
    } else {
      appliedVolume = nativeVolume * want;
      if (video.volume !== appliedVolume) video.volume = appliedVolume;
    }
  }

  function onNavigate() { send({ type: 'dub-left', video: film, epoch }); stop(); }
  const HANDLERS = { play: onPlay, pause: onPause, seeked: onSeeked, seeking: onSeeking, ratechange: report, volumechange: report, waiting: report,
    playing: report, timeupdate: onTime };

  function unbindVideo() {
    if (!video) return;
    for (const [e, f] of Object.entries(HANDLERS)) video.removeEventListener(e, f);
    captureVolume();
    if (appliedVolume != null) video.volume = nativeVolume;
    if (route?.on) {
      route.gain.gain.cancelScheduledValues(route.ctx.currentTime);
      route.gain.gain.value = 1;
    }
    video = route = appliedVolume = null;
  }

  function bindVideo(v) {
    if (video === v) return;
    unbindVideo();
    video = v;
    if (!video) return;
    nativeVolume = video.volume;
    expect.play = expect.pause = 0;
    const currentRoute = route = typeof AudioContext === 'function' ? routeOf(video) : null;
    route?.ready?.then(() => { if (video === v && route === currentRoute) report(); })
      .catch(() => { if (route === currentRoute) route = null; });
    for (const [e, f] of Object.entries(HANDLERS)) video.addEventListener(e, f);
  }

  function updatePlayback() {
    if (ytVideoId(location) !== film) { onNavigate(); return; }
    const ad = isAd();
    bindVideo(findVideo());
    if (ad !== wasAd) {
      wasAd = ad;
      playingAtSeek = false;
      seekTo = null;
      if (ad) endSeam();
      showSubs(); drawNote();
    }
    check(); report();
  }

  // The dub switched on: the video is held until a safe reserve is voiced (a finished dub plays at once).
  function start({ duck: d, subs: s, note: n, uiLanguage, epoch: owner } = {}) {
    stop();
    if (d != null) duck = Math.min(1, Math.max(0, +d || 0));
    if (s != null) subsOn = !!s;
    VoiceOnUI.setLanguage(uiLanguage);
    note = n || '';
    bindVideo(findVideo());
    if (!video) throw new Error('No video found on this page');
    film = ytVideoId(location);
    epoch = owner;
    wasAd = isAd();
    filmTime = wasAd ? 0 : video.currentTime;
    document.addEventListener('yt-navigate-start', onNavigate);
    document.addEventListener('visibilitychange', onVisibility);
    window.addEventListener?.('pagehide', onNavigate);
    if (typeof MutationObserver === 'function' && player()) {
      adObserver = new MutationObserver(updatePlayback);
      adObserver.observe(player(), { attributes: true, attributeFilter: ['class'] });
    }
    on = true;
    if (!wasAd) hold();
    timer = setInterval(updatePlayback, TICK);
    report();
    return { duration: video.duration, at: video.currentTime };
  }

  // The Translator API runs in the isolated document. A new language pack needs a real click.
  let translation = null;
  function closeTranslation() {
    const session = translation;
    translation = null;
    session?.button?.remove();
    session?.controller.abort();
    session?.engine?.destroy();
  }

  async function translateChrome(owner, source, target, lines, last) {
    const owns = () => on && epoch === owner && film === ytVideoId(location);
    if (!owns()) return { error: 'chromeFailed' };
    if (!globalThis.Translator) return { error: 'chromeUnavailable' };
    const pair = source + ' → ' + target;
    if (translation?.pair !== pair) {
      closeTranslation();
      const session = translation = { pair, controller: new AbortController() };
      const options = { sourceLanguage: source, targetLanguage: target };
      const { signal } = session.controller;
      async function create(event) {
        if (event) {
          if (!event.isTrusted || !owns() || signal.aborted) return;
          event.preventDefault();
          event.stopPropagation();
          session.button.remove();
          session.button = null;
        }
        try {
          const engine = await Translator.create({ ...options, signal });
          if (signal.aborted || !owns()) engine.destroy();
          else session.engine = engine;
        } catch (e) {
          if (signal.aborted) return;
          if (!event && e.name === 'NotAllowedError') promptDownload();
          else session.error = 'chromeFailed';
        }
      }
      function promptDownload() {
        const b = session.button = document.createElement('button');
        b.type = 'button';
        b.id = 'voiceon-chrome-translate';
        b.style.cssText = 'position:absolute;z-index:1000;top:42%;left:50%;transform:translateX(-50%);' +
          'border:1px solid #fff;border-radius:10px;padding:12px 18px;background:#164abe;color:white;' +
          'font:600 16px/1.3 Arial,sans-serif;cursor:pointer;pointer-events:auto';
        b.textContent = VoiceOnUI.t('chromeDownload', { pair });
        b.addEventListener('click', create);
        (player() || video.parentElement).appendChild(b);
      }
      try {
        const state = await Translator.availability(options);
        if (!owns() || signal.aborted) return { error: 'chromeFailed' };
        if (state === 'unavailable') session.error = 'chromeUnavailable';
        else if (state === 'available') await create();
        else promptDownload();
      } catch { session.error = 'chromeUnavailable'; }
    }
    if (!owns() || !translation || translation.pair !== pair) return { error: 'chromeFailed' };
    const session = translation;
    if (session.error) { closeTranslation(); return { error: session.error }; }
    if (!session.engine) return { wait: true };
    const result = [];
    try {
      const signal = AbortSignal.any([session.controller.signal, AbortSignal.timeout(600000)]);
      const text = lines.map(line => line.text.replace(/\s+/g, ' ')).join('\n');
      const translated = (await session.engine.translate(text, { signal })).trim().split(/\r?\n/);
      if (!owns() || session !== translation || translated.length !== lines.length) throw new Error();
      for (const [k, line] of lines.entries()) {
        const t = translated[k].trim();
        if (!t) throw new Error();
        result.push({ i:line.i, t });
      }
      if (last) closeTranslation();
      return { lines: result };
    } catch {
      if (session === translation) closeTranslation();
      return { error: 'chromeFailed' };
    }
  }

  // Off: the video is let go as it is (a paused one stays paused), its own sound is given back.
  function stop(owner) {
    if (owner != null && epoch !== owner) return;
    closeTranslation();
    endSeam();
    on = false; waiting = false;
    clearInterval(timer); timer = null;
    unbindVideo();
    subs?.remove(); subs = null; shown = -1; phrases = [];
    noteEl?.remove(); noteEl = null; note = ''; offerTranslator = false;
    document.removeEventListener('yt-navigate-start', onNavigate);
    document.removeEventListener('visibilitychange', onVisibility);
    window.removeEventListener?.('pagehide', onNavigate);
    adObserver?.disconnect(); adObserver = null;
    edges = []; voiced = new Set(); final = false; voiceCost = null;
    seekTo = null; playingAtSeek = false; film = ''; epoch = null;
  }

  // background.js -> page
  function setReady(e, r, f = false, cost = null) { voiceCost = cost; edges = e || []; voiced = new Set(r || []); final = !!f; lower(); check(); report(); return voiced.size; }
  const setNote = (text, offer = false) => { offerTranslator = offer; note = text || ''; drawNote(); return note; };
  const setLanguage = (language, text, offer) => { VoiceOnUI.setLanguage(language); return setNote(text, offer); };
  const setDuck = (x) => { duck = Math.min(1, Math.max(0, +x || 0)); lower(); return duck; };
  const setSubs = (v) => { subsOn = !!v; shown = -1; showSubs(); return subsOn; };
  const subsShown = () => subsOn;
  const setPhrases = (list) => { phrases = list || []; shown = -1; showSubs(); return phrases.length; };
  const isWaiting = () => waiting;
  const info = () => {
    const v = findVideo();
    const id = ytVideoId(location);
    const title = document.querySelector('h1.ytd-watch-metadata, h1.title')?.textContent?.trim() || document.title.replace(/ - YouTube$/, '');
    return v && id ? { video: id, title, paused: v.paused, at: isAd() ? (on ? filmTime : 0) : v.currentTime,
      duration: v.duration, on: on && film === id } : null;
  };

  window.__voiceOnDub = { version: VERSION, alive,
    start, stop, info, translateChrome, setPhrases, setDuck, setReady, setNote, setLanguage, setSubs, subsShown, isWaiting, seamHold, seamDone };
})();
