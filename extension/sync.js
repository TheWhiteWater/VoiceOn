// How the dub track follows the video (docs/spec/video-dub.md). A pure rule, tested in tests/sync.test.mjs.
// Reports from dub.js are aged by their time in transit (Date.now() is one clock for every page of the browser).
// A big gap (the user seeked) moves the track; a small one is closed by playing up to 8% faster or slower for a
// couple of seconds, which is not heard, instead of jumping, which is.
// Wrapped: the file is put into a page again when the dub is switched on again (a const twice would throw).
(() => {
const SYNC_JUMP = 0.3;        // seconds: beyond this the track is moved
const SYNC_OK = 0.04;         // seconds: closer than this counts as in step
const SYNC_NUDGE = 0.08;      // most the speed is changed to catch up
const SYNC_CATCHUP = 2;       // seconds over which a small gap is closed

function syncPlan({ audioT, t, rate = 1, sent = 0, now = 0, paused = false }) {
  const target = paused || !sent ? t : t + Math.max(0, now - sent) / 1000 * rate;
  const gap = target - audioT;                      // > 0: the track is behind the video
  if (Math.abs(gap) > SYNC_JUMP) return { seek: target, rate, gap };
  if (Math.abs(gap) <= SYNC_OK) return { seek: null, rate, gap };
  const k = Math.max(-SYNC_NUDGE, Math.min(SYNC_NUDGE, gap / SYNC_CATCHUP));
  return { seek: null, rate: rate * (1 + k), gap };
}
globalThis.syncPlan = syncPlan;

// Version 6 (docs/spec/video-dub.md): piece k of the track runs from edges[k] to edges[k+1] (seconds of video); the
// server makes them in any order, the viewer's position first, and says which are `ready`.
function pieceAt(edges, t) {
  for (let k = 0; k + 1 < edges.length; k++) if (t >= edges[k] && t < edges[k + 1]) return k;
  return -1;
}
globalThis.pieceAt = pieceAt;

// A missing measurement (including older servers) keeps the conservative 180 s gate.
// Budget two typical synthesis calls plus a margin. At >1x keep at least a minute.
// A machine unable to sustain playback needs the full reserve.
const START_AHEAD = 180;
function startAhead(cost, rate) {
  if (!Number.isFinite(cost) || cost <= 0 || !Number.isFinite(rate) || rate <= 0 ||
      cost * rate >= 0.8) return START_AHEAD;
  return Math.min(START_AHEAD, Math.max(rate > 1 ? 60 : 15, Math.ceil((6 + cost * 60) * rate)));
}
function dubGate({ edges = [], ready = [], t = 0, final = false, cost, rate = 1 }) {
  if (edges.length < 2) return { ok: !!final, here: !!final, ahead: 0, need: final ? 0 : START_AHEAD };
  const end = edges.at(-1);
  if (final || t >= end) return { ok: true, here: true, ahead: Math.max(0, end - t), need: Math.max(0, end - t) };
  const have = new Set(ready);
  let k = pieceAt(edges, Math.max(0, t)), reach = t;
  const here = have.has(k);
  while (k >= 0 && k + 1 < edges.length && have.has(k)) { reach = edges[k + 1]; k++; }
  const ahead = Math.max(0, reach - t), need = Math.min(startAhead(cost, rate), end - t);
  return { ok: ahead >= need - 1e-6, here, ahead, need };
}
globalThis.dubGate = dubGate;

// Which pieces of a dub track the player holds. Chrome keeps about 12 MB of audio in a MediaSource (30 s of FLAC is
// about 1.3 MB); past that appendBuffer fails with QuotaExceededError and a long video went silent after 4.5 minutes
// (0.13.1). So only the ready pieces from just behind the position to PIECES_AHEAD seconds ahead are held: `drop` the
// ones outside, `append` the missing ones, the piece under the position first.
const PIECES_AHEAD = 150;     // seconds of track loaded ahead of the position
const PIECES_BEHIND = 30;     // seconds kept behind it (a short step back needs no reload)
const PIECES_REACH = 180;     // seconds: nor one ending past this (0.18: a piece runs up to 75 s, pieces stay ~12 MB)
function pieceWindow({ pos = 0, edges = [], ready = [], have = [] }) {
  const held = new Set(have), ok = new Set(ready);
  const n = Math.max(0, edges.length - 1);
  const under = Math.max(0, pieceAt(edges, pos));
  const far = (k) => k > under + 1 && (edges[k] > pos + PIECES_AHEAD || edges[k + 1] > pos + PIECES_REACH);
  const drop = [...held].filter((k) => edges[k + 1] < pos - PIECES_BEHIND || far(k) || k >= n).sort((a, b) => a - b);
  const append = [];
  for (let k = under; k < n && !far(k); k++) {
    if (ok.has(k) && !held.has(k)) append.push(k);
  }
  return { append, drop };
}
globalThis.pieceWindow = pieceWindow;
})();

// Shorts (docs/spec/video-dub.md, «Shorts», 0.26): a Short has its own player, #shorts-player, with the same API
// (getPlayerResponse, setOption, captions) but without the control bar; there is no #movie_player on its page.
function ytPlayerId(pathname) { return /^\/shorts\//.test(pathname || '') ? 'shorts-player' : 'movie_player'; }
globalThis.ytPlayerId = ytPlayerId;
function ytVideoId({ pathname = '', search = '' } = {}) {
  return ((search || '').match(/[?&]v=([\w-]+)/) || [])[1]
    || (pathname.match(/^\/(?:shorts|embed)\/([\w-]{6,})/) || [])[1] || '';
}
globalThis.ytVideoId = ytVideoId;
