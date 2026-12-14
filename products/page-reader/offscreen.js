// Page Reader keeps the audio and paragraph prefetch alive when its popup closes.
const audio = new Audio();       // reading
audio.preservesPitch = true;
const blobs = new Map();          // url -> Promise<blob URL>
const order = [];                 // urls in fetch order, oldest first, for eviction
let token = 0;                    // which 'play' command is current
let audioPlayId = null;
let lastProgress = 0;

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

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  if (msg.to !== 'player') return false;
  switch (msg.type) {
    case 'play': play(msg); reply(true); break;
    case 'pause': audio.pause(); reply({ t: audio.currentTime }); break;
    case 'resume': audio.play().then(() => reply(true), (e) => reply({ error: e.message })); return true;
    case 'set':
      if (msg.rate != null) audio.playbackRate = msg.rate;
      if (msg.volume != null) audio.volume = msg.volume;
      reply(true); break;
    case 'stop': token++; audioPlayId = null; audio.pause(); audio.removeAttribute('src'); audio.load(); reply(true); break;
    default: reply(false);
  }
  return false;
});
