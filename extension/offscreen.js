// VoiceOn player: two <audio> elements, one for reading pages, one for the dub of a video (version 7: the two tools
// never stop each other). Lives in an offscreen document so the sound
// keeps going when the popup closes and the service worker sleeps. Fetches each paragraph's WAV from the
// local server (long-poll: the server answers when the paragraph is synthesised) and keeps a few ahead.
const audio = new Audio();       // reading
audio.preservesPitch = true;
const dubAudio = new Audio();    // the dub track
dubAudio.preservesPitch = true;
// 0.17 («Стыки»): the voice past the end of a piece, played while the video waits there. The player switches by
// itself, at the end of the piece to the sample (a timer, then 2 ms steps), from the hold fetched ahead, and goes on
// with the track when the video does. The page is told SEAM_LEAD before the voice ends, by the hold's own position
// (its sound starts ~0.17 s after "playing", so wall time is wrong), and starts the video within a few ms; the
// track then goes on from where the video is and what is left of the hold (its 0.1 s of silence) is dropped. Were the
// track to go on by itself at "ended" (which comes late) it ran ahead of the video and was pulled back: a step (0.17).
const holdAudio = new Audio();
const SEAM_LEAD = 0.05;                              // seconds: told this much before the voice ends
let seamK = -1, seamAt = 0, seamTimer = null, tellTimer = null, seamTold = false, seamSync = null;
const holdUrl = (t, k) => `${t.base}&i=${k}&hold=1`;
async function holdsAhead(t) {                       // the holds of the pieces around the position, as blobs
  const nearby = k => t.ready.includes(k) && Math.abs(t.edges[k + 1] - t.pos) <= 150;
  for (const [k, url] of t.holdBlobs) {
    if (url && k !== seamK && !nearby(k)) {
      URL.revokeObjectURL(url);
      t.holdBlobs.delete(k);
    }
  }
  for (const k of Object.keys(t.holds).map(Number)) {
    if (t.my !== dubToken) return;
    if (t.holdBlobs.has(k) || !nearby(k)) continue;
    t.holdBlobs.set(k, null);
    try {
      const r = await fetch(holdUrl(t, k));
      const blob = r.ok ? await r.blob() : null;
      if (blob && t.my === dubToken && nearby(k)) t.holdBlobs.set(k, URL.createObjectURL(blob));
      else t.holdBlobs.delete(k);
    } catch { t.holdBlobs.delete(k); }
  }
}
function nextSeam(t, ct) {                           // the next piece end with a hold, not taken on this pass
  let best = -1;
  for (const k of Object.keys(t.holds).map(Number)) {
    const e = t.edges[k + 1];
    if (e == null || t.seamsDone.has(k) || e < ct - 0.05) continue;
    if (best < 0 || e < t.edges[best + 1]) best = k;
  }
  return best;
}
function watchSeam() {
  clearTimeout(seamTimer); seamTimer = null;
  const t = track;
  if (!t || t.my !== dubToken || seamK >= 0 || dubAudio.paused) return;
  const ct = dubAudio.currentTime, k = nextSeam(t, ct);
  if (k < 0) return;
  const left = (t.edges[k + 1] - ct) / (dubAudio.playbackRate || 1);
  if (left <= 0.003) return seamStart(t, k);
  if (left > 2) return;                               // looked at again by the next sync
  seamTimer = setTimeout(watchSeam, left > 0.03 ? (left - 0.025) * 1000 : 2);
}
function seamStart(t, k) {
  dubAudio.pause();
  seamK = k; seamAt = t.edges[k + 1]; t.seamsDone.add(k);
  holdAudio.src = t.holdBlobs.get(k) || holdUrl(t, k);
  holdAudio.volume = dubAudio.volume;
  seamTold = false; seamSync = null;
  holdAudio.play().catch(seamEnd);
  tell({ type: 'seam', k, at: seamAt });
}
function seamTell() {                                // the video may go on: its voice ends in SEAM_LEAD
  clearTimeout(tellTimer); tellTimer = null;
  if (seamK < 0 || seamTold) return;
  seamTold = true; tell({ type: 'hold-done' });
}
function seamWatch() {                              // by where the voice is: it starts ~0.17 s after "playing"
  clearTimeout(tellTimer); tellTimer = null;
  if (seamK < 0 || seamTold) return;
  const len = Number(track?.holds?.[seamK]) || holdAudio.duration;   // the server's length: a blob's may be unknown
  const left = len - holdAudio.currentTime - SEAM_LEAD;
  if (!isFinite(left) || left <= 0.003) return seamTell();
  tellTimer = setTimeout(seamWatch, left > 0.03 ? (left - 0.02) * 1000 : 2);
}
holdAudio.addEventListener('playing', seamWatch);
holdAudio.addEventListener('timeupdate', seamWatch);
function seamEnd() {                                 // the voice at the seam is done: the track follows the video
  if (seamK < 0) return;
  seamTell();
  seamK = -1;
  if (Math.abs(dubAudio.currentTime - seamAt) > 0.01) dubAudio.currentTime = seamAt;
  const s = seamSync; seamSync = null;
  if (s && !s.paused) {                              // the video already went on: the track starts where it is
    const at = s.t + Math.max(0, Date.now() - (s.sent || Date.now())) / 1000 * (s.rate || 1);
    if (at - dubAudio.currentTime > 0.04) dubAudio.currentTime = at;
    trackSync(s);
  }
}
holdAudio.onended = seamEnd;
holdAudio.onerror = seamEnd;
dubAudio.addEventListener('timeupdate', watchSeam);
dubAudio.addEventListener('playing', watchSeam);
function holdStop() { seamK = -1; seamSync = null; clearTimeout(tellTimer); holdAudio.pause(); holdAudio.removeAttribute('src'); holdAudio.load(); }   // a jump or the person's play
const blobs = new Map();          // url -> Promise<blob URL>
const order = [];                 // urls in fetch order, oldest first, for eviction
let token = 0;                    // which 'play' command is current
let audioPlayId = null;
let lastProgress = 0;

const tell = (msg) => chrome.runtime.sendMessage({ to: 'bg', ...msg }).catch(() => {});
// errors of the player go to the error log (area player)
addEventListener('error', (e) => tell({ type: 'log', area: 'player', message: e.error?.stack || e.message }));
addEventListener('unhandledrejection', (e) => tell({ type: 'log', area: 'player', message: e.reason?.stack || String(e.reason) }));

function fetchBlob(url) {
  if (!blobs.has(url)) {
    const p = fetch(url).then(async (r) => {
      if (!r.ok) throw Object.assign(new Error(`HTTP ${r.status}`), { status: r.status });
      return URL.createObjectURL(await r.blob());
    }).catch((e) => { blobs.delete(url); throw e; });
    blobs.set(url, p); order.push(url);
    while (order.length > 8) { const old = order.shift(); blobs.get(old)?.then(URL.revokeObjectURL).catch(() => {}); blobs.delete(old); }
  }
  return blobs.get(url);
}

// fit (video dubbing): seconds the phrase may take; it is sped up to fit, but never past rate * maxFactor
async function play({ url, playId, prefetch = [], rate = 1, volume = 1, seek = 0, fit = 0, maxFactor = 1.6 }) {
  const my = ++token;
  audioPlayId = null;
  audio.pause();
  try {
    const src = await fetchBlob(url);
    if (my !== token) return;
    audioPlayId = playId;
    audio.src = src; audio.volume = volume;
    if (fit || seek) {
      if (audio.readyState < 1) await new Promise((ok) => {
        const ready = () => { audio.removeEventListener('loadedmetadata', ready); audio.removeEventListener('error', ready); ok(); };
        audio.addEventListener('loadedmetadata', ready);
        audio.addEventListener('error', ready);
      });
      if (my !== token) return;
      if (fit) rate = Math.min(rate * maxFactor, Math.max(rate, audio.duration / fit));
    }
    audio.playbackRate = rate;
    if (seek && Number.isFinite(audio.duration)) audio.currentTime = Math.min(seek, Math.max(0, audio.duration - 0.01));
    await audio.play();
    if (my !== token) return;
    tell({ type: 'player-playing', playId, rate, duration: audio.duration, fit });
    for (const u of prefetch) { try { await fetchBlob(u); } catch {} }   // in order, so the server keeps the queue order
  } catch (e) {
    if (my === token) tell({ type: 'player-error', playId, message: e.message || String(e), status: e.status || 0 });
  }
}

audio.addEventListener('ended', () => tell({ type: 'player-ended', playId: audioPlayId }));
audio.addEventListener('timeupdate', () => {
  const now = Date.now();
  if (now - lastProgress < 400) return;
  lastProgress = now;
  tell({ type: 'player-progress', playId: audioPlayId, t: audio.currentTime, d: audio.duration || 0 });
});
audio.addEventListener('error', () => tell({ type: 'player-error', playId: audioPlayId, message: 'audio element error', status: 0 }));

// Video dubbing: one track as long as the video, kept at the video's position (docs/spec/video-dub.md, v2). Since
// version 5 it comes in pieces while the rest is still voiced: each piece (FLAC in fragmented MP4) is appended to
// one MediaSource at its place on the timeline, so the <audio> plays it as one continuous track.
const PIECE_TYPE = 'audio/mp4; codecs="flac"';
// Only the pieces around the position are held (pieceWindow in sync.js): Chrome keeps about 12 MB of audio in a
// MediaSource, 9 pieces, and refused the 10th, so a long video went silent at 4:30.
let dubToken = 0;                // which track is current
let track = null;                 // {ms, sb, base, edges, ready, final, have, pos, busy, my} (version 6: pieces edge to edge)
let trackUrl = '', finishOpening = null;

function stopTrack() {
  ++dubToken;
  finishOpening?.();
  clearTimeout(seamTimer);
  holdStop();
  if (track) {
    for (const url of track.holdBlobs.values()) if (url) URL.revokeObjectURL(url);
    track.holdBlobs.clear();
    track = null;
  }
  dubAudio.pause();
  dubAudio.removeAttribute('src');
  dubAudio.load();
  if (trackUrl) URL.revokeObjectURL(trackUrl);
  trackUrl = '';
}

function setTrackVolume(volume) {
  dubAudio.volume = holdAudio.volume = volume;
}
async function trackOpen({ base, volume = 1, pos = 0 }) {
  stopTrack();
  const my = dubToken;
  const ms = new MediaSource();
  setTrackVolume(volume);
  const opened = new Promise(resolve => {
    finishOpening = () => {
      ms.removeEventListener('sourceopen', finishOpening);
      finishOpening = null;
      resolve();
    };
    ms.addEventListener('sourceopen', finishOpening);
  });
  trackUrl = URL.createObjectURL(ms);
  dubAudio.src = trackUrl;
  await opened;
  if (my !== dubToken) return;
  const sb = ms.addSourceBuffer(PIECE_TYPE); sb.mode = 'segments';
  track = { ms, sb, base, edges: [], ready: [], final: false, have: new Set(), pos, busy: null, my,
    holds: {}, holdBlobs: new Map(), seamsDone: new Set() };
}
// 0.19 («Целая дорожка»): the whole dub as one file, taken whole (a blob) and played as it is; trackSync keeps it with
// the video. A server busy putting an old dub together, or restarting, is waited for.
async function trackWhole({ url, volume = 1, pos = 0 }) {
  stopTrack();
  const my = dubToken;
  setTrackVolume(volume);
  let blob = null;
  for (let i = 0; !blob; i++) {
    if (my !== dubToken) return;
    try { const r = await fetch(url); if (r.ok) blob = await r.blob(); } catch {}
    if (!blob) await new Promise((ok) => setTimeout(ok, Math.min(5000, 1000 + 500 * i)));
  }
  if (my !== dubToken) return;
  trackUrl = URL.createObjectURL(blob);
  dubAudio.src = trackUrl;
  await new Promise((ok) => { dubAudio.addEventListener('loadedmetadata', ok, { once: true }); setTimeout(ok, 3000); });
  if (my === dubToken) dubAudio.currentTime = pos;
}
function trackMore({ edges, ready, final, holds }) {
  const t = track;
  if (!t) return Promise.resolve();
  Object.assign(t, { edges: edges || [], ready: ready || [], final: !!final, holds: holds || {} });
  holdsAhead(t);
  return trackFill(t);
}
const want = (t) => pieceWindow({ pos: t.pos, edges: t.edges, ready: t.ready, have: [...t.have] });   // sync.js
// A piece from the server; a server being restarted (or briefly down) is waited for, up to a minute, before the dub
// is given up: the extension asks for the job again meanwhile, and a finished dub is served from disk.
async function pieceOf(t, k) {
  for (let i = 0; ; i++) {                           // version 7: never given up while it is wanted
    if (t.my !== dubToken) return null;
    if (i && !want(t).append.includes(k)) return null;   // seeked away
    try {
      const r = await fetch(`${t.base}&i=${k}`);
      if (r.ok) return await r.arrayBuffer();
    } catch {}
    await new Promise((ok) => setTimeout(ok, Math.min(5000, 1000 + 500 * i)));
  }
}
const sbDone = (sb) => new Promise((ok, no) => {
  sb.addEventListener('updateend', ok, { once: true }); sb.addEventListener('error', () => no(new Error('append failed')), { once: true });
});
// Loads the missing pieces around t.pos and lets go of the ones far from it, one step at a time, so a seek in the
// middle is taken into account at once. One fill at a time; a call while it runs makes it look again when done.
function trackFill(t) {
  if (t.busy) { t.again = true; return t.busy; }
  t.busy = (async () => {
    do {
      t.again = false;
      for (;;) {
        if (t.my !== dubToken) return;
        const w = want(t);
        if (w.drop.length) {
          const k = w.drop[0];
          t.sb.remove(t.edges[k], t.edges[k + 1]); await sbDone(t.sb);
          t.have.delete(k); continue;
        }
        if (!w.append.length) break;
        const k = w.append[0];
        const buf = await pieceOf(t, k);
        if (t.my !== dubToken || !buf) return;
        t.sb.timestampOffset = t.edges[k];
        try { t.sb.appendBuffer(buf); }
        catch (e) {                                  // still full: let go of everything behind the position, once
          if (e.name !== 'QuotaExceededError' || t.pos < 5) throw e;
          t.sb.remove(0, Math.max(0, t.pos - 5)); await sbDone(t.sb);
          for (const h of [...t.have]) if (t.edges[h + 1] <= t.pos - 5) t.have.delete(h);
          t.sb.timestampOffset = t.edges[k]; t.sb.appendBuffer(buf);
        }
        await sbDone(t.sb);
        t.have.add(k);
      }
      const last = t.edges.length - 2;
      if (t.final && t.have.has(last) && t.ms.readyState === 'open') t.ms.endOfStream();
    } while (t.again);
  })().catch((e) => tell({ type: 'track-error', message: e.message || String(e) }))
    .finally(() => { t.busy = null; });
  return t.busy;
}
function trackSync({ t, rate = 1, paused, sent = 0, ad }) {
  if (ad) {
    if (seamK >= 0) holdStop();
    dubAudio.pause();
    return;
  }
  if (!dubAudio.src) return;
  if (seamK >= 0) {                                  // the voice at a seam: the video waits for it
    seamSync = { t, rate, paused, sent };
    if (paused || !seamTold) return;
    holdAudio.pause(); return seamEnd();             // it went on (as told): what is left of the hold is silence
  }
  if (track && track.my === dubToken) {                     // the pieces follow the video's position
    track.pos = t;
    const w = want(track);
    if (w.append.length || w.drop.length) trackFill(track);
    if (!track.have.has(pieceAt(track.edges, t))) {      // not voiced here yet: the video is heard as it is
      if (!dubAudio.paused) dubAudio.pause();
      return;
    }
  }
  const p = syncPlan({ audioT: dubAudio.currentTime, t, rate, sent, now: Date.now(), paused });   // sync.js
  if (Math.abs(dubAudio.playbackRate - p.rate) > 0.001) dubAudio.playbackRate = p.rate;
  if (p.seek != null) {
    dubAudio.currentTime = Math.min(p.seek, dubAudio.duration || p.seek);
    if (track) for (const k of [...track.seamsDone]) if (track.edges[k + 1] > p.seek) track.seamsDone.delete(k);   // a jump back
  }
  if (paused && !dubAudio.paused) dubAudio.pause();
  else if (!paused && dubAudio.paused && t < (dubAudio.duration || Infinity)) dubAudio.play().catch(() => {});
  if (track) { holdsAhead(track); watchSeam(); }
}

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  if (msg.to !== 'player') return false;
  switch (msg.type) {
    case 'track-open': trackOpen(msg).then(() => reply(true)); return true;
    case 'track-more': trackMore(msg); reply(true); break;
    case 'track-whole': trackWhole(msg).then(() => reply(true), (e) => reply({ error: e.message })); return true;
    case 'track-sync': trackSync(msg); reply(true); break;
    case 'play': play(msg); reply(true); break;
    case 'pause': audio.pause(); reply({ t: audio.currentTime }); break;
    case 'resume': audio.play().then(() => reply(true), (e) => reply({ error: e.message })); return true;
    case 'set':
      if (msg.rate != null) audio.playbackRate = msg.rate;
      if (msg.volume != null) audio.volume = msg.volume;
      reply(true); break;
    case 'stop': token++; audioPlayId = null; audio.pause(); audio.removeAttribute('src'); audio.load(); reply(true); break;
    case 'hold-stop': holdStop(); reply(true); break;
    case 'track-stop': stopTrack(); reply(true); break;
    case 'track-set': if (msg.volume != null) setTrackVolume(msg.volume); reply(true); break;
    default: reply(false);
  }
  return false;
});
