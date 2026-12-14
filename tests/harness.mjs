// A test bench for the extension's service worker (extension/background.js) and the dub script it puts into the
// YouTube page (extension/dub.js): both run as they are, in their own contexts, against a fake Chrome, a fake
// YouTube page with a <video>, and a fake VoiceOn server. Timers fire at once, so minutes of waiting take
// milliseconds. Used by tests/background.test.mjs.
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

import { productDirectory } from './built-products.mjs';
const tick = () => new Promise((ok) => setImmediate(ok));

// ---- the VoiceOn server ----------------------------------------------------------------------------
export class FakeServer {
  constructor({ steps = ['queued', 'translating', 'voicing', 'mixing', 'ready'], ready = false, route = '' } = {}) {
    this.opts = { route };        // where the dub's text came from, as the server's manifest says (0.21)
    this.steps = steps;           // the states a job goes through, one per status request
    this.readyAtOnce = ready;     // a dub made before: ready at the first request
    this.jobs = new Map();
    this.prepares = [];           // bodies of /dub/prepare that start a dub
    this.logs = [];               // bodies of POST /log (the error log)
    this.checks = [];             // bodies of /dub/prepare with check: "is this dub made?"
    this.up = true;
    this.failWith = null;         // a job ends in this error instead of 'ready'
    this.piece = 30;
    // version 6: (job) => the pieces ready at its current step, a number (the first n) or a list; default: none
    // until ready, then all
    this.pieceAt = null;
    this.allPieces = 4;
    this.positions = [];          // bodies of POST /dub/position: where the viewer is
    this.holds = {};              // 0.17: piece -> seconds the video waits at its end for the voice
  }
  restart() { this.jobs.clear(); }                 // a restarted server has forgotten its jobs
  async fetch(url, opts = {}) {
    if (!this.up) throw new TypeError('Failed to fetch');
    const u = new URL(url), body = opts.body ? JSON.parse(opts.body) : null;
    const res = (status, obj) => ({ ok: status < 400, status, json: async () => obj });
    if (u.pathname === '/dub/position') { this.positions.push(body); return res(200, { ok: true }); }
    if (u.pathname === '/dub/cancel') { (this.cancels ||= []).push(body.job); return res(200, { ok: true }); }   // 0.28
    if (u.pathname === '/prefetch') {
      this.reads = (this.reads || 0) + 1;
      if (this.prefetchGate) await this.prefetchGate;
      return res(200, { ids: body.paragraphs.map((_, i) => `p${i}`), langs: body.paragraphs.map(() => 'ru') });
    }
    if (u.pathname === '/log') { this.logs.push(body); return res(200, { ok: true }); }
    if (u.pathname === '/health') return res(200, { ok: true, ready: true, langs: ['ru', 'en', 'zh'], voices: {} });
    if (u.pathname === '/dub/prepare' && body.check) {
      this.checks.push(body);
      if (!this.readyAtOnce) return res(200, { job: 'new', state: 'new' });
    }
    if (u.pathname === '/dub/prepare') {
      this.prepares.push(body);
      const id = `job${this.prepares.length}`;
      const job = { id, body, step: this.readyAtOnce ? this.steps.length - 1 : 0 };
      this.jobs.set(id, job);
      return res(200, this.status(job, false));
    }
    const job = this.jobs.get(u.searchParams.get('job'));
    if (u.pathname === '/dub/piece') {
      const i = +u.searchParams.get('i');
      return job && this.ready(job).includes(i) ? res(200, { piece: i }) : res(404, { detail: 'not ready' });
    }
    if (u.pathname === '/dub/status') return job ? res(200, this.status(job, true)) : res(404, { detail: 'unknown job' });
    if (u.pathname === '/dub/manifest') {
      return job ? res(200, { lang: job.body.lang, captions: { language: 'zh', auto: true }, ...(this.opts && this.opts.route ? { route: this.opts.route } : {}),
        phrases: [{ start: 1, duration: 2, caption_start: 1, text: 'первая фраза' }, { start: 4, duration: 2, caption_start: 4, text: 'вторая' }] })
        : res(404, { detail: 'unknown job' });
    }
    return res(404, { detail: 'not found' });
  }
  status(job, advance) {
    if (advance && job.step < this.steps.length - 1) job.step++;
    let state = this.steps[job.step];
    if (state === 'ready' && this.failWith) state = 'error';
    const edges = Array.from({ length: this.allPieces + 1 }, (_, k) => k * this.piece);
    if (this.whole) {               // 0.19: one track, ready when the whole video is voiced
      return { job: job.id, state, done: job.step, total: this.steps.length - 1, eta_s: null, error: this.failWith || '',
        whole: true, edges: [0, this.allPieces * this.piece], ready: state === 'ready' ? [0] : [], holds: {} };
    }
    return { job: job.id, state, done: job.step, total: this.steps.length - 1, eta_s: null, error: this.failWith || '',
      edges, ready: state === 'error' ? [] : this.ready(job), holds: this.holds };
  }
  ready(job) {
    const all = [...Array(this.allPieces).keys()];
    if (this.steps[job.step] === 'ready') return all;
    const r = this.pieceAt ? this.pieceAt(job) : 0;
    return Array.isArray(r) ? r.filter((k) => k < this.allPieces) : all.slice(0, Math.max(0, r));
  }
}

// ---- a YouTube watch page with a playing video ---------------------------------------------------------
class FakeVideo {
  constructor() { Object.assign(this, { paused: false, currentTime: 30, playbackRate: 1, volume: 1, seeking: false, duration: 120 }); this.l = {}; }
  seek(t) { this.currentTime = t; this.seeking = true; this.emit('seeking'); this.seeking = false; this.emit('seeked'); }
  addEventListener(t, f, o) { (this.l[t] ||= []).push({ f, once: !!o?.once }); }
  removeEventListener(t, f) { this.l[t] = (this.l[t] || []).filter((x) => x.f !== f); }
  emit(t) { for (const x of [...(this.l[t] || [])]) { if (x.once) this.removeEventListener(t, x.f); x.f({ type: t }); } }
  play() { if (this.paused) { this.paused = false; this.emit('play'); } return Promise.resolve(); }
  advance(s) { if (!this.paused) { this.currentTime += s; this.emit('timeupdate'); } }
  pause() { if (!this.paused) { this.paused = true; this.emit('pause'); } }
}

// The page's player with captions (bench.captionTracks): told to show a track, it asks YouTube for it with a token,
// as the real one does; the address shows up in the page's resource timings (extension/captions.js reads them).
function player(bench) {
  const p = { appendChild() {}, classList: { contains: (c) => c === 'ad-showing' && bench.ad }, getPlayerResponse: () => bench.playerResponse, modules: [],
    loadModule: (m) => p.modules.push(m), unloadModule: () => {},
    getOption: (m, k) => (k === 'tracklist' ? [] : (bench.shownTrack || {})),   // bench.shownTrack: the captions on screen
    setOption: (m, k, v) => {
      // the real player does not ask YouTube again for the track it already shows (seen 2026-12-08, RGFtqhv4Hwg)
      const same = v && v.languageCode && bench.shownTrack && bench.shownTrack.languageCode === v.languageCode;
      bench.shownTrack = v; bench.captionsShown.push(v);
      const asked = `https://www.youtube.com/api/timedtext?v=${bench.videoId}&lang=${v?.languageCode}&pot=TOKEN&fmt=srv3`;
      // bench.lateRequest: the real player asks a moment later, not while setOption runs (seen 2026-12-11)
      if (v && v.languageCode && !same) { if (bench.lateRequest) setTimeout(() => bench.resource(asked), 5); else bench.resource(asked); }
    } };
  return p;
}

// Elements the page scripts make (our subtitles, the note on the player) keep their text for the tests to read.
function page(bench, tabId, video = bench.video, videoId = bench.videoId) {
  const made = (bench.made ||= {});
  const el = () => { const e = { style: {}, isConnected: true, appendChild() {}, text: '',
    remove() { e.isConnected = false; }, set textContent(v) { e.text = String(v); }, get textContent() { return e.text; } };
    return e; };
  const thePlayer = player(bench);
  const hidden = new FakeVideo(); hidden.paused = true;   // 0.26: the hidden #movie_player's empty video on a Short page
  const docListeners = {};
  const doc = {
    title: 'Ролик - YouTube', head: { appendChild() {} }, body: { appendChild() {} },
    visibilityState: 'visible', hidden: false,
    querySelector: (s) => (/video/.test(s) ? (bench.shorts ? hidden : video) : /h1/.test(s) ? { textContent: 'Ролик' } : null),
    getElementById: (id) => (id === (bench.shorts ? 'shorts-player' : 'movie_player') ? { ...thePlayer, querySelector: (q) => (/video/.test(q) ? video : null), appendChild: (e) => { if (e.id) made[`${tabId}:${e.id}`] = e; e.isConnected = true; } }
      : bench.shorts && id === 'movie_player' ? { querySelector: () => hidden, appendChild() {}, getPlayerResponse: () => ({ videoDetails: { videoId: 'hiddenplayr' } }) } : null),
    createElement: el,
    addEventListener: (t, f) => { (docListeners[t] ||= []).push(f); },
    removeEventListener: (t, f) => { docListeners[t] = (docListeners[t] || []).filter((x) => x !== f); },
    emit: (t) => { for (const f of [...(docListeners[t] || [])]) f({ type: t }); },
  };
  const ctx = vm.createContext({
    document: doc, location: bench.shorts ? { hostname: 'www.youtube.com', pathname: `/shorts/${videoId}`, search: '' }
      : { hostname: 'www.youtube.com', pathname: '/watch', search: `?v=${videoId}` },
    URLSearchParams, URL, Date, Math, JSON, Promise, console, Infinity, isFinite, Set,
    navigator: (bench.nav ||= { userActivation: { isActive: true } }),   // isActive false: not the person's doing
    setTimeout: (f) => { setImmediate(f); return 0; }, clearTimeout() {},
    performance: { getEntriesByType: () => bench.resources.slice(0, 250).map((name) => ({ name })) },
    PerformanceObserver: class { constructor(f) { this.f = f; } observe() { bench.observers.add(this); } disconnect() { bench.observers.delete(this); } },
    fetch: async (u) => bench.timedtext(new URL(u)),
    setInterval: (f) => { bench.ticks.push(f); return bench.ticks.length; }, clearInterval: (id) => { if (id) bench.ticks[id - 1] = null; },
    chrome: { runtime: { id: 'ext', getManifest: () => bench.manifest,
      sendMessage: (m) => bench.toBackground(m, { tab: { id: tabId } }) } },
  });
  ctx.window = ctx;
  ctx.video = video;
  return ctx;
}

// ---- Chrome around the service worker ------------------------------------------------------------------
export class Bench {
  constructor(server = new FakeServer(), { shorts = false, product = 'voiceon' } = {}) {
    this.server = server;
    this.shorts = shorts;            // 0.26: the page is a Short: #shorts-player, and a hidden #movie_player beside it
    this.read = file => readFileSync(new URL(file, productDirectory(product)), 'utf8');
    this.manifest = JSON.parse(this.read('manifest.json'));
    this.videoId = 'abcdefghijk';
    this.video = new FakeVideo();
    this.playerResponse = { videoDetails: { videoId: this.videoId }, captions: null };
    this.ticks = [];                                 // dub.js position reports (setInterval), run by tick()
    this.resources = Array.from({ length: 250 }, (_, i) => `https://www.youtube.com/asset${i}.js`);   // timing buffer full
    this.observers = new Set(); this.captionsShown = []; this.timedtextAsked = [];
    this.captionEvents = { en: [{ tStartMs: 1000, dDurationMs: 2000, segs: [{ utf8: 'hello there' }] }],
      'en>ru': [{ tStartMs: 1000, dDurationMs: 2000, segs: [{ utf8: 'привет' }] }] };
    this.session = {}; this.local = {};             // chrome.storage: kept across a worker restart
    this.player = [];                                // messages to the offscreen player
    this.tabs = new Map([[7, page(this, 7)]]);
    this.boot();
  }

  // A fresh service worker: a new context, the same storage (what Chrome does when it wakes the worker up).
  boot() {
    this.listeners = [];
    const store = (obj) => ({
      get: async (keys) => { const out = {}; for (const k of [].concat(keys)) if (k in obj) out[k] = structuredClone(obj[k]); return out; },
      set: async (o) => { Object.assign(obj, structuredClone(o)); },
    });
    const bench = this, ev = (name) => ({ addListener: (f) => (bench.events[name] ||= []).push(f) });
    this.events = {};
    this.installed = []; this.popups = []; this.popupTargets = [];
    this.injected ||= [];
    const chrome = {
      runtime: {
        id: 'ext', getManifest: () => this.manifest, getURL: (f) => 'chrome-extension://ext/' + f,
        onMessage: { addListener: (f) => this.listeners.push(f) }, onStartup: ev('startup'), onInstalled: { addListener: (f) => this.installed.push(f) },
        sendMessage: async (m) => { if (m.to === 'player') {   // Chrome closes a silent offscreen document (bench.offscreen)
          if (!bench.offscreen) throw new Error('Could not establish connection. Receiving end does not exist.');
          bench.player.push(m); return true; } return undefined; },
        getContexts: async () => (bench.offscreen ? [{}] : []), sendNativeMessage: async () => ({ ok: false }),
      },
      offscreen: { createDocument: async () => { bench.offscreen = true; } },
      storage: { session: store(this.session), local: store(this.local) },
      action: { setTitle({title}) { bench.actionTitle = title; }, setBadgeText() {}, setBadgeBackgroundColor() {},   // bench.popups: what was opened; bench.noPopup: Chrome refuses
        setPopup: async ({tabId, popup}) => { bench.popupTargets.push([tabId, popup]); },
        openPopup: async () => { if (bench.noPopup) throw new Error('Could not find an active browser window.'); bench.popups.push('popup'); } },
      windows: { create: async (o) => { bench.popups.push(o.url); return { id: 1 }; } },
      contextMenus: { removeAll(done) { bench.menus = {}; done(); }, create({id, title}) { (bench.menus ||= {})[id] = title; },
        update(id, {title}) { (bench.menus ||= {})[id] = title; }, onClicked: ev('menu') }, commands: { onCommand: ev('command') },
      tabs: { onRemoved: ev('tabRemoved'), onActivated: ev('tabActivated'), query: async ({ url }) => [...this.tabs.keys()].filter(() => /youtube/.test(url)).map((id) => ({ id, url: 'https://www.youtube.com/watch?v=' + this.videoId })) },
      scripting: {
        insertCSS: async () => {},
        executeScript: async ({ target, func, args = [], files }) => {
          const pg = this.tabs.get(target.tabId);
          if (files) { this.injected.push(...files.map((f) => [target.tabId, f])); for (const f of files) vm.runInContext(this.read(f), pg); return [{ result: undefined }]; }
          return [{ result: vm.runInContext(`(${func})`, pg)(...args) }];   // the function runs in the page
        },
      },
    };
    const ctx = vm.createContext({
      chrome, console, URL, URLSearchParams, AbortSignal, Date, Math, JSON, Promise, structuredClone,
      fetch: (u, o) => this.server.fetch(u, o),
      // short waits pass at once; a long one (a timeout of 10 s and more) is never reached by a test
      setTimeout: (f, ms = 0) => { if (ms < 10000) setImmediate(f); return 0; }, clearTimeout() {},
    });
    ctx.self = ctx;
    ctx.importScripts = (...files) => files.forEach((f) => vm.runInContext(this.read(f), ctx));
    vm.runInContext(this.read('background.js'), ctx);
    this.bg = ctx;
  }

  fire(name, ...args) { return Promise.all((this.events[name] || []).map((f) => f(...args))); }
  tickPage() { for (const f of this.ticks) if (f) f(); }
  // another YouTube tab with a video of its own
  addTab(tabId, videoId = 'zyxwvutsrqp') {
    const v = new FakeVideo(); this.tabs.set(tabId, page(this, tabId, v, videoId)); return v;
  }
  // the person goes to another tab or minimises the window, and comes back
  setVisible(tabId, visible) {
    const doc = this.tabs.get(tabId).document;
    doc.visibilityState = visible ? 'visible' : 'hidden'; doc.hidden = !visible; doc.emit('visibilitychange');
  }
  // the note VoiceOn shows on the player ('' when none)
  note(tabId = 7) { const e = this.made?.[`${tabId}:voiceon-note`]; return e && e.isConnected && e.style.display !== 'none' ? e.text : ''; }
  // YouTube moved this tab to another video in place (yt-navigate)
  navigate(tabId, videoId) {
    const pg = this.tabs.get(tabId);
    pg.document.emit('yt-navigate-start');
    pg.location.search = `?v=${videoId}`;
    pg.video.currentTime = 0;
  }
  resource(name) { this.resources.push(name); for (const o of this.observers) o.f({ getEntries: () => [{ name }] }); }
  // YouTube's caption server: only an address with the player's token gets the track (a plain request gets nothing)
  timedtext(u) {
    this.timedtextAsked.push(u.toString());
    const lang = u.searchParams.get('lang'), tl = u.searchParams.get('tlang');
    // a token of an earlier request (bench.oldRequest) has run out: YouTube answers with nothing
    const ev = u.searchParams.get('pot') && u.searchParams.get('pot') !== 'OLD' && this.captionEvents[tl ? `${lang}>${tl}` : lang];
    return { ok: true, status: 200, text: async () => (ev ? JSON.stringify({ events: ev }) : '') };
  }

  // a message from the page (yt.js) or the popup, answered as Chrome would
  toBackground(msg, sender = { tab: { id: 7 } }) {
    return new Promise((reply) => {
      let answered = false;
      for (const f of this.listeners) if (f(msg, sender, (r) => { answered = true; reply(r); }) === true) return;
      if (!answered) reply(undefined);
    });
  }
  fromPage(msg, tabId = 7) { return this.toBackground({ to: 'bg', ...msg }, { tab: { id: tabId } }); }
  fromPopup(msg) { return this.toBackground({ to: 'bg', ...msg }, {}); }
  state(tabId = 7) { return this.fromPage({ type: 'get-state', tabCheck: true }, tabId); }

  // run until cond() holds (each step lets every pending timer and promise go once)
  async until(cond, what = 'condition', steps = 3000) {
    for (let i = 0; i < steps; i++) { if (await cond()) return; await tick(); }
    throw new Error(`never happened: ${what}`);
  }
  async settle(steps = 200) { for (let i = 0; i < steps; i++) await tick(); }
}
