// VoiceOn on YouTube: a button in the player's control bar, next to captions. It opens a panel like the
// player's own settings menu (docs/spec/video-dub.md, versions 4 and 7): the dub on or off, the language to hear, the
// captions to take, the voice, the dub's and the video's volume. The dub is switched on per video; a video it was on
// for is dubbed again when this tab shows it again (dub-here, sent while the tab is visible). While the dub is
// prepared a ring around the icon shows the progress; when it plays a bar under the icon is lit, as under the
// captions icon. Where the player has no such bar (Shorts, an older layout) a floating button turns the dub on and
// off. The state comes from the service worker once a second; the dub itself is dub.js and background.js.
(() => {
  if (window.__voiceOnFab?.alive()) return;
  const ACCENT = '#f59e0b';
  const POS_KEY = 'voiceon_fab_pos';
  const SIZE = 44, R = 19, C = 2 * Math.PI * R;           // floating button and its ring
  const BR = 15, BC = 2 * Math.PI * BR;                    // ring around the icon in the player (48 x 40 button)

  const css = `
    .voiceon-btn { position: relative; display: inline-flex !important; align-items: center; justify-content: center; }
    .voiceon-btn svg { width: 48px; height: 40px; overflow: visible; }
    .voiceon-btn.voiceon-short { position: absolute !important; right: 10px; bottom: 120px; z-index: 60; width: 48px;
      height: 48px; padding: 0; border: 0; border-radius: 50%; background: rgba(0,0,0,.45); color: #fff; cursor: pointer; }
    .voiceon-btn.voiceon-short svg { width: 40px; height: 34px; }
    .voiceon-btn .icon { color: inherit; }
    .voiceon-btn .ring, .voiceon-btn .lit, .voiceon-btn .err { display: none; }
    .voiceon-btn .ring circle { fill: none; stroke-width: 2.5; }
    .voiceon-btn .ring .track { stroke: rgba(255,255,255,.22); }
    .voiceon-btn .ring .bar { stroke: ${ACCENT}; stroke-linecap: round; transition: stroke-dashoffset .4s;
      transform: rotate(-90deg); transform-origin: 24px 20px; }
    .voiceon-btn[data-state="preparing"] .ring, .voiceon-btn[data-state="waiting"] .ring { display: inline; }
    .voiceon-btn[data-state="preparing"] .icon, .voiceon-btn[data-state="waiting"] .icon { opacity: .7; }
    .voiceon-btn[data-state="playing"] .lit, .voiceon-btn[data-state="paused"] .lit { display: inline; }
    .voiceon-btn[data-state="error"] .err, .voiceon-btn[data-partial] .err { display: inline; }
    /* the translated subtitles: on and off by their own button, like YouTube's captions (dimmed when off) */
    @keyframes voiceon-spin { to { transform: rotate(270deg); } }
    #voiceon-tip { position: absolute; z-index: 70; background: rgba(28,28,28,.92); color: #fff; border-radius: 8px;
      padding: 6px 10px; font: 500 13px/18px "YouTube Sans", Roboto, Arial, sans-serif; max-width: 340px;
      pointer-events: none; white-space: normal; }
    #voiceon-tip small { display: block; color: #bbb; font-weight: 400; font-size: 12px; }
    #voiceon-fab { position: fixed; z-index: 2147483646; width: ${SIZE}px; height: ${SIZE}px; border-radius: 50%;
      background: #0f0f0f; color: #f1f1f1; display: grid; place-items: center; cursor: pointer; user-select: none;
      touch-action: none; box-shadow: 0 2px 10px rgba(0,0,0,.35); border: 1px solid #3a3a3a; }
    #voiceon-fab:hover { border-color: #5a5a5a; }
    #voiceon-fab:focus-visible { outline: 2px solid ${ACCENT}; outline-offset: 2px; }
    #voiceon-fab svg.glyph { width: 22px; height: 22px; position: relative; }
    #voiceon-fab svg.ring { position: absolute; inset: 0; width: ${SIZE}px; height: ${SIZE}px; transform: rotate(-90deg); }
    #voiceon-fab .track { fill: none; stroke: #2a2a2a; stroke-width: 3; }
    #voiceon-fab .bar { fill: none; stroke: ${ACCENT}; stroke-width: 3; stroke-linecap: round; transition: stroke-dashoffset .4s; }
    #voiceon-fab:not([data-state="preparing"]):not([data-state="waiting"]) .ring { display: none; }
    #voiceon-fab[data-state="playing"], #voiceon-fab[data-state="paused"] { border-color: ${ACCENT}; }
    #voiceon-fab[data-state="error"] { border-color: #b91c1c; }
    #voiceon-panel { position: absolute; z-index: 71; width: 312px; max-width: calc(100% - 24px); overflow-y: auto;
      background: rgba(28,28,28,.92); color: #eee; border-radius: 12px; padding: 8px 0; box-sizing: border-box;
      font: 500 14px/20px "YouTube Sans", Roboto, Arial, sans-serif; text-shadow: 0 0 2px rgba(0,0,0,.5);
      user-select: none; scrollbar-width: thin; scrollbar-color: rgba(255,255,255,.3) transparent; }
    #voiceon-panel * { box-sizing: border-box; }
    #voiceon-panel button { all: unset; box-sizing: border-box; cursor: pointer; }
    #voiceon-panel .row { display: flex; align-items: center; gap: 14px; width: 100%; min-height: 40px; padding: 0 12px 0 14px; }
    #voiceon-panel button.row:hover, #voiceon-panel button.row:focus-visible { background: rgba(255,255,255,.1); }
    #voiceon-panel button.row:focus-visible { outline: 2px solid rgba(255,255,255,.6); outline-offset: -2px; }
    #voiceon-panel svg.i { width: 24px; height: 24px; flex: none; }
    #voiceon-panel .label { flex: 1; min-width: 0; }
    #voiceon-panel .value { color: #aaa; font-weight: 400; max-width: 180px; min-width: 0; display: flex; align-items: center; gap: 2px; }
    #voiceon-panel .value span { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    #voiceon-panel .value svg { width: 20px; height: 20px; flex: none; }
    #voiceon-panel .sep { height: 1px; background: rgba(255,255,255,.12); margin: 4px 0; }
    #voiceon-panel .subtitle-row { display: flex; align-items: center; }
    #voiceon-panel .subtitle-row [role=switch] { flex: 1; min-width: 0; }
    #voiceon-panel .subtitle-row .more { flex: none; width: 40px; padding: 0; justify-content: center; position: relative; }
    #voiceon-panel .more::before { content: ""; position: absolute; left: 0; height: 20px; border-left: 1px solid rgba(255,255,255,.18); }
    #voiceon-panel .more svg { width: 20px; height: 20px; }
    #voiceon-panel .switch { width: 36px; height: 14px; border-radius: 7px; background: rgba(255,255,255,.3); position: relative;
      flex: none; margin-right: 4px; transition: background .15s; }
    #voiceon-panel .switch::after { content: ""; position: absolute; top: -3px; left: -2px; width: 20px; height: 20px;
      border-radius: 50%; background: #f1f1f1; box-shadow: 0 1px 3px rgba(0,0,0,.5); transition: transform .15s, background .15s; }
    #voiceon-panel [aria-checked="true"] .switch { background: rgba(245,158,11,.55); }
    #voiceon-panel [aria-checked="true"] .switch::after { transform: translateX(20px); background: ${ACCENT}; }
    #voiceon-panel .status { overflow-wrap: anywhere; padding: 0 14px 6px 52px; color: #aaa; font: 400 12px/16px Roboto, Arial, sans-serif; }
    #voiceon-panel .status.err { color: #fca5a5; }
    #voiceon-panel .status .retry { display: block; color: #fff; padding: 4px 0; text-decoration: underline; }
    #voiceon-panel .retry:focus-visible { outline: 2px solid rgba(255,255,255,.6); }
    #voiceon-panel .copied { padding: 0 14px 6px 52px; color: #aaa; font: 400 12px/16px Roboto, Arial, sans-serif; }
    #voiceon-panel .progress { height: 3px; border-radius: 2px; background: rgba(255,255,255,.18); margin-top: 6px; overflow: hidden; }
    #voiceon-panel .progress i { display: block; height: 100%; background: ${ACCENT}; transition: width .4s; }
    #voiceon-panel .slider { padding: 4px 14px 8px; }
    #voiceon-panel .slider .top { display: flex; align-items: center; gap: 14px; min-height: 28px; }
    #voiceon-panel .slider output { color: #aaa; font-weight: 400; font-variant-numeric: tabular-nums; min-width: 40px; text-align: right; }
    #voiceon-panel input[type=range] { -webkit-appearance: none; appearance: none; display: block; width: calc(100% - 38px);
      margin: 2px 0 0 38px; height: 16px; background: transparent; cursor: pointer; }
    #voiceon-panel input[type=range]::-webkit-slider-runnable-track { height: 3px; border-radius: 2px;
      background: linear-gradient(to right, #fff var(--v), rgba(255,255,255,.25) var(--v)); }
    #voiceon-panel input[type=range]::-webkit-slider-thumb { -webkit-appearance: none; width: 13px; height: 13px; margin-top: -5px;
      border-radius: 50%; background: #fff; }
    #voiceon-panel input[type=range]:focus-visible { outline: 2px solid rgba(255,255,255,.6); outline-offset: 2px; border-radius: 4px; }
    #voiceon-panel .head { display: flex; align-items: center; gap: 6px; min-height: 40px; padding: 0 12px 0 6px;
      border-bottom: 1px solid rgba(255,255,255,.2); margin: -8px 0 8px; width: 100%; font-weight: 500; }
    #voiceon-panel .head:hover, #voiceon-panel .head:focus-visible { background: rgba(255,255,255,.1); }
    #voiceon-panel .head svg { width: 24px; height: 24px; }
    #voiceon-panel .opt { padding-left: 14px; }
    #voiceon-panel .opt .tick { width: 24px; height: 24px; flex: none; visibility: hidden; }
    #voiceon-panel .opt[aria-checked="true"] .tick { visibility: visible; }
    #voiceon-panel .opt .label small { display: block; color: #aaa; font: 400 12px/16px Roboto, Arial, sans-serif; }
    #voiceon-panel .opt { padding-top: 6px; padding-bottom: 6px; }
    @media (prefers-reduced-motion: reduce) { .voiceon-btn .bar, #voiceon-fab .bar { transition: none; animation: none; } }`;

  // a voice: a head and the sound coming from it; drawn on a 24 px grid like the player's own icons
  const VOICE = '<circle cx="9" cy="8.5" r="3.6" fill="none" stroke="currentColor" stroke-width="2"/>' +
    '<path d="M2.5 20a6.5 6.5 0 0 1 13 0" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>' +
    '<path d="M17.2 6.6a4 4 0 0 1 0 5.8M19.9 4a7.7 7.7 0 0 1 0 11" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>';
  // icons of the panel rows, on the same 24 px grid
  const ICON = {
    copy: '<rect x="8" y="8" width="12" height="12.5" rx="2.2" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M15.5 5.5V5a1.5 1.5 0 0 0-1.5-1.5H5.5A1.5 1.5 0 0 0 4 5v9.5A1.5 1.5 0 0 0 5.5 16H6" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>',
    translate: '<path d="M3.5 5.5h9M8 3.5v2M5.5 5.5c.6 3.6 3 6.4 6.5 7.6M10.5 5.5c-.8 3.5-3.2 6.3-6.6 7.6" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/><path d="M12.5 20.5l4-9.5 4 9.5M14 17h5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>',
    captions: '<rect x="3" y="5" width="18" height="14" rx="2.5" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M10.2 10.3a2.2 2.2 0 1 0 0 3.4M16.7 10.3a2.2 2.2 0 1 0 0 3.4" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>',
    text: '<path d="M5 6.5h14M5 11h14M5 15.5h14M5 20h8" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>',
    gear: '<circle cx="12" cy="12" r="3" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M12 3.5v2.2M12 18.3v2.2M3.5 12h2.2M18.3 12h2.2M6 6l1.6 1.6M16.4 16.4 18 18M6 18l1.6-1.6M16.4 7.6 18 6" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>',
    person: '<circle cx="12" cy="8" r="3.6" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M5 20a7 7 0 0 1 14 0" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>',
    loud: '<path d="M4 9.5v5h3.4L12 18.2V5.8L7.4 9.5z" fill="currentColor"/><path d="M15.2 9.2a4 4 0 0 1 0 5.6M17.8 6.6a7.6 7.6 0 0 1 0 10.8" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>',
    quiet: '<path d="M4 9.5v5h3.4L12 18.2V5.8L7.4 9.5z" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/><path d="M15.2 9.2a4 4 0 0 1 0 5.6" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>',
    chev: '<path d="M9.5 7l5 5-5 5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>',
    back: '<path d="M14.5 7l-5 5 5 5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>',
    tick: '<path d="M5.5 12.5l4.2 4.2 8.8-9.4" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
  };
  const svg = (name, cls = 'i') => `<svg class="${cls}" viewBox="0 0 24 24" aria-hidden="true">${name === 'voice' ? VOICE : ICON[name]}</svg>`;
  const esc = (t) => String(t ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
  const M = window.VoiceOnMenu;
  const { t, msg, format } = VoiceOnUI;

  let btn, fab, tip, panel, page = 'main', drawn = '', timer, state = {}, misses = 0;
  let copied = null;                                      // 0.29: what the last copy of the captions said, for this video
  let tracks = { video: '', tracks: [] };                 // caption tracks of the video, from the page's player
  const isWatch = () => /^\/(watch|shorts\/)/.test(location.pathname);
  const isShort = () => /^\/shorts\//.test(location.pathname);
  const player = () => document.getElementById(ytPlayerId(location.pathname));
  // After the extension is reloaded this script is cut off (sendMessage throws "Extension context invalidated"): it
  // takes its button and panel away; the reloaded extension puts a new script into the page (background.js).
  const alive = () => { try { return !!chrome.runtime?.id; } catch { return false; } };
  const send = (msg) => {
    const video = videoId();
    try {
      if (alive()) return chrome.runtime.sendMessage({ to: 'bg', pageVideo: video, ...msg })
        .then((result) => video === videoId() ? result : null).catch(() => null);
    } catch {}
    retire(); return Promise.resolve(null);
  };
  const act = () => send({ type: 'dub-switch' }).then((s) => s && render(s));

  function style() {
    const old = document.getElementById('voiceon-style');
    if (old) { if (old.textContent !== css) old.textContent = css; return; }      // a reloaded extension: its own css
    const s = document.createElement('style'); s.id = 'voiceon-style'; s.textContent = css;
    document.head.appendChild(s);
  }

  // ---- the button in the player ---------------------------------------------------------------------
  function controls() {
    if (isShort()) {                                  // 0.26: a Short has no control bar: the button sits on its player
      const p = document.getElementById('shorts-player');
      return p && p.offsetParent !== null ? p : null;
    }
    const bar = document.querySelector('#movie_player .ytp-right-controls-left')
      || document.querySelector('#movie_player .ytp-right-controls');
    return bar && bar.offsetParent !== null ? bar : null;
  }
  function mount() {
    const bar = controls();
    if (!bar) return false;
    if (btn?.isConnected && bar.contains(btn)) return true;
    btn?.remove();
    btn = document.createElement('button');
    btn.className = 'ytp-button voiceon-btn' + (isShort() ? ' voiceon-short' : '');
    btn.setAttribute('aria-haspopup', 'dialog');
    btn.setAttribute('aria-expanded', 'false');
    btn.innerHTML = `<svg viewBox="0 0 48 40" aria-hidden="true">
      <g class="ring"><circle class="track" cx="24" cy="20" r="${BR}"/>
        <circle class="bar" cx="24" cy="20" r="${BR}" stroke-dasharray="${BC}" stroke-dashoffset="${BC}"/></g>
      <g class="icon" transform="translate(12 8)">${VOICE}</g>
      <rect class="lit" x="14" y="34" width="20" height="3" rx="1.5" fill="${ACCENT}"/>
      <circle class="err" cx="35" cy="9" r="3.5" fill="#ef4444"/></svg>`;
    btn.addEventListener('click', (e) => { e.stopPropagation(); panel ? closePanel() : openPanel(); });
    btn.addEventListener('mouseenter', () => { if (!panel) showTip(btn, true); });
    btn.addEventListener('mouseleave', hideTip);
    if (isShort()) bar.appendChild(btn);
    else bar.insertBefore(btn, bar.querySelector('.ytp-subtitles-button') || bar.firstChild);
    render(state);
    return true;
  }

  // ---- the floating button, where the player has no control bar --------------------------------------
  function buildFab() {
    if (fab?.isConnected) return;
    fab = document.createElement('div');
    fab.id = 'voiceon-fab'; fab.tabIndex = 0; fab.setAttribute('role', 'button');
    fab.innerHTML = `<svg class="ring" viewBox="0 0 ${SIZE} ${SIZE}"><circle class="track" cx="${SIZE / 2}" cy="${SIZE / 2}" r="${R}"/>
      <circle class="bar" cx="${SIZE / 2}" cy="${SIZE / 2}" r="${R}" stroke-dasharray="${C}" stroke-dashoffset="${C}"/></svg>
      <svg class="glyph" viewBox="0 0 24 24">${VOICE}</svg>`;
    try {
      const { x, y } = JSON.parse(localStorage.getItem(POS_KEY));
      fab.style.left = `${Math.min(Math.max(0, x), innerWidth - SIZE)}px`;
      fab.style.top = `${Math.min(Math.max(0, y), innerHeight - SIZE)}px`;
    } catch { fab.style.right = '24px'; fab.style.bottom = '24px'; }
    document.body.appendChild(fab);
    drag();
    fab.addEventListener('mouseenter', () => showTip(fab, false));
    fab.addEventListener('mouseleave', hideTip);
    fab.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); act(); } });
    render(state);
  }
  function drag() {
    let sx, sy, sl, st, down = false, moved = false;
    fab.addEventListener('pointerdown', (e) => {
      down = true; moved = false; sx = e.clientX; sy = e.clientY;
      const r = fab.getBoundingClientRect(); sl = r.left; st = r.top; fab.setPointerCapture(e.pointerId);
    });
    fab.addEventListener('pointermove', (e) => {
      if (!down) return;
      const dx = e.clientX - sx, dy = e.clientY - sy;
      if (Math.abs(dx) + Math.abs(dy) > 5) moved = true;
      if (!moved) return;
      fab.style.left = `${Math.min(Math.max(0, sl + dx), innerWidth - SIZE)}px`;
      fab.style.top = `${Math.min(Math.max(0, st + dy), innerHeight - SIZE)}px`;
      fab.style.right = 'auto'; fab.style.bottom = 'auto'; hideTip();
    });
    fab.addEventListener('pointerup', () => {
      if (!down) return; down = false;
      const r = fab.getBoundingClientRect();
      try { localStorage.setItem(POS_KEY, JSON.stringify({ x: r.left, y: r.top })); } catch {}
      if (!moved) act();
    });
  }

  // ---- tooltip: above the player button like the player's own, beside the floating one -----------------
  function showTip(el, inPlayer) {
    hideTip();
    tip = document.createElement('div'); tip.id = 'voiceon-tip';
    tip.lang = VoiceOnUI.language;
    tip.innerHTML = tipText(state);
    const host = inPlayer ? player() : document.body;
    if (!host) return;
    if (!inPlayer) tip.style.position = 'fixed';
    host.appendChild(tip);
    const r = el.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight;
    if (inPlayer) {
      const p = host.getBoundingClientRect();
      const left = Math.min(Math.max(8, r.left - p.left + r.width / 2 - w / 2), p.width - w - 8);
      tip.style.left = `${left}px`; tip.style.top = `${r.top - p.top - h - 10}px`;
    } else {
      tip.style.top = `${r.top + r.height / 2 - h / 2}px`;
      tip.style.left = `${r.left > innerWidth / 2 ? r.left - w - 10 : r.right + 10}px`;
    }
  }
  function hideTip() { tip?.remove(); tip = null; }

  // ---- the panel at the player button: like the player's settings menu ---------------------------------
  const videoId = () => ytVideoId(location);                // 0.26: also /shorts/<id>
  const dubLang = () => (M.supportsTarget(state.dubLang) ? state.dubLang : M.defaultTarget);
  const sourceNow = () => (state.dubSource?.video === videoId() ? state.dubSource.source : '');
  function voiceList() {
    const lang = dubLang();
    const got = (state.serverVoices?.[lang] || []).filter((v) => M.isVoice(v, lang));
    return got.length ? got : M.PRESETS;
  }
  function voiceNow() {
    const lang = dubLang(), available = voiceList();
    const selected = state.voices?.[lang];
    if (available.includes(selected)) return selected;
    if (lang === 'uk' && selected?.startsWith('qwen-uk:')) {
      const fallback = selected.replace('qwen-uk:', 'omnivoice:');
      if (available.includes(fallback)) return fallback;
    }
    if (state.prep?.lang === lang && available.includes(state.prep.voice)) return state.prep.voice;
    return available[0];
  }

  function openPanel() {
    hideTip();
    page = 'main';
    panel = document.createElement('div');
    drawn = '';
    panel.id = 'voiceon-panel'; panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-label', t('menuTitle'));
    btn.setAttribute('aria-expanded', 'true');
    btn.setAttribute('aria-controls', panel.id);
    // the player must not see what happens here: a double click is full screen, space is pause, arrows seek
    for (const t of ['click', 'dblclick', 'mousedown', 'mouseup', 'pointerdown', 'pointerup', 'keydown', 'keyup', 'keypress', 'wheel'])
      panel.addEventListener(t, (e) => {
        e.stopPropagation();
        if (t === 'keydown' && e.key === 'Escape') {
          e.preventDefault();
          if (page === 'main') { closePanel(); btn?.focus(); }
          else back();
        }
        if (t === 'keydown' && e.target.matches('[data-pick]') && ['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(e.key)) {
          e.preventDefault();
          const options = [...panel.querySelectorAll('[data-pick]')];
          const index = options.indexOf(e.target);
          const next = e.key === 'Home' ? 0 : e.key === 'End' ? options.length - 1 :
            (index + (e.key === 'ArrowDown' ? 1 : -1) + options.length) % options.length;
          options[next].focus();
        }
      });
    panel.addEventListener('click', onPanelClick);
    panel.addEventListener('input', onPanelInput);
    panel.addEventListener('change', onPanelChange);
    player().appendChild(panel);
    drawPanel(true);
    document.addEventListener('pointerdown', outside, true);
    document.addEventListener('keydown', escapeOutside, true);
    send({ type: 'dub-voices' }).then(s => { if (panel && s) render(s); });
    if (tracks.video !== videoId())
      send({ type: 'dub-tracks' }).then((r) => { if (r) { tracks = r; if (panel && page !== 'voice') drawPanel(); } });
  }
  function closePanel() {
    panel?.remove(); panel = null;
    btn?.setAttribute('aria-expanded', 'false');
    btn?.removeAttribute('aria-controls');
    document.removeEventListener('pointerdown', outside, true);
    document.removeEventListener('keydown', escapeOutside, true);
  }
  function outside(e) { if (panel && !panel.contains(e.target) && !btn?.contains(e.target)) closePanel(); }
  function escapeOutside(e) {
    if (e.key === 'Escape' && panel && !panel.contains(e.target)) closePanel();
  }

  function placePanel() {
    const host = player();
    if (!panel || !btn?.isConnected || !host) return closePanel();
    const p = host.getBoundingClientRect(), r = btn.getBoundingClientRect();
    const top = Math.max(0, p.top) + 4;
    // Very short players need the first row even when there is almost no room above the controls.
    const bottom = Math.min(p.bottom - 4, innerHeight - 4, Math.max(top + 56, r.top - 8));
    panel.style.maxHeight = `${Math.max(0, bottom - top)}px`;
    panel.style.bottom = `${p.bottom - bottom}px`;
    const w = panel.offsetWidth;
    panel.style.left = `${Math.min(Math.max(12, r.left - p.left + r.width / 2 - w / 2), p.width - w - 12)}px`;
  }

  function voiceFailureMessage(s) {
    if (s.voiceUnavailable) return t('gpuHint');
    if (s.voiceFailure === 'partial') return t('partialDub', s);
    if (s.voiceFailure === 'error') return t('failedDub');
    return '';
  }
  function statusLine(s) {
    if (s.canChangeTranslator) return `<div class="status err">${esc(s.note)}` +
      `<button class="retry" type="button" data-act="settings">${t('changeTranslator')}</button>` +
      `<button class="retry" type="button" data-act="retry">${t('retryTranslation')}</button></div>`;
    const failure = voiceFailureMessage(s);
    if (failure) return `<div class="status err">${esc(failure)}` +
      `<button class="retry" type="button" data-act="retry">${t('retryDub')}</button></div>`;
    const v = view(s);
    if (v === 'error') return `<div class="status err">${esc(t('serverOfflineTitle') + '. ' + t('startFromPopup'))}</div>`;
    if (v === 'preparing' || v === 'waiting') {
      if (s.note) return `<div class="status">${esc(s.note)}</div>`;
      const frac = s.need ? Math.min(1, s.ahead / s.need) : 0.03;
      return `<div class="status">${esc(buffered(s) + '. ' + t('autoResume'))}` +
        `<div class="progress"><i style="width:${(Math.max(0.03, frac) * 100).toFixed(1)}%"></i></div></div>`;
    }
    if (v === 'playing' || v === 'paused') {
      const p = s.prep || {};
      const source = s.captions ? esc(t('captionOrigin', { source: s.captions })) : '';
      if (p.state && p.state !== 'ready' && p.edges?.length) {   // watched while the rest is made (version 6)
        const all = p.edges.at(-1) || 0, done = voicedSeconds(p);
        const frac = all ? Math.min(1, done / all) : 0;
        const what = t('voicedProgress', { done: clock(done), total: clock(all) });
        return `<div class="status">${source ? source + '<br>' : ''}${esc(what)}<div class="progress"><i style="width:${(frac * 100).toFixed(1)}%"></i></div></div>`;
      }
      return source ? '<div class="status">' + source + '</div>' : '';
    }
    return '';
  }
  // seconds of the video voiced so far: the ready pieces (version 6: made in any order, the viewer's place first)
  const voicedSeconds = (p) => (p.ready || []).reduce((n, k) => n + ((p.edges[k + 1] ?? 0) - (p.edges[k] ?? 0)), 0);
  const clock = (t) => { t = Math.max(0, Math.floor(t)); const m = Math.floor(t / 60), h = Math.floor(m / 60);
    return h ? `${h}:${String(m % 60).padStart(2, '0')}:${String(t % 60).padStart(2, '0')}` : `${m}:${String(t % 60).padStart(2, '0')}`; };
  const pct = (x) => `${Math.round((x ?? 1) * 100)}%`;
  function slider(id, icon, label, value) {
    return `<div class="slider"><div class="top">${svg(icon)}<span class="label">${label}</span><output>${pct(value)}</output></div>` +
      `<input type="range" data-set="${id}" min="0" max="1" step="0.05" value="${value}" aria-label="${label}" style="--v:${pct(value)}"></div>`;
  }
  function choose(id, label, value) {
    return `<button class="row" type="button" data-page="${id}" aria-haspopup="menu">${svg(id === 'lang' ? 'translate' : id === 'source' ? 'text' : 'person')}` +
      `<span class="label">${label}</span><span class="value"><span>${esc(value)}</span>${svg('chev', '')}</span></button>`;
  }
  function back() {
    const from = page;
    page = from === 'source' ? 'subtitles' : 'main';
    drawPanel(true);
    panel.querySelector(`[data-page="${from}"]`)?.focus();
  }
  function heading(title) {
    const destination = page === 'source' ? t('backCaptions') : t('backVoiceover');
    return `<button class="head" type="button" data-act="back" aria-label="${destination}">${svg('back', '')}<span>${title}</span></button>`;
  }
  function list(title, options, current) {
    return heading(title) + `<div role="menu" aria-label="${title}">` +
      options.map((o) => `<button class="row opt" type="button" role="menuitemradio" data-pick="${esc(o.value)}" aria-checked="${o.value === current}">` +
        `${svg('tick', 'tick')}<span class="label">${esc(o.label)}${o.hint ? `<small>${esc(o.hint)}</small>` : ''}</span></button>`).join('') + '</div>';
  }
  function copyStatus(result) {
    if (result.words == null) return format(result.message);
    return t('copied', { name: M.trackName(result.code, result.name, result.auto), words: VoiceOnUI.wordCount(result.words) });
  }
  function drawPanel(focus = false) {
    if (!panel) return;
    const languageChanged = panel.lang !== VoiceOnUI.language;
    panel.lang = VoiceOnUI.language;
    panel.setAttribute('aria-label', t('menuTitle'));
    const s = state, on = ['preparing', 'waiting', 'playing', 'paused'].includes(view(s));
    const langLabel = M.LANGS.find((l) => l.value === dubLang())?.label;
    let html;
    if (page === 'lang') html = list(t('translateTo'), M.LANGS, dubLang());
    else if (page === 'source') html = list(t('subtitleSource'), M.sourceOptions(tracks.tracks), sourceNow());
    else if (page === 'voice') html = list(t('voice'), voiceList().map((v) => ({ value: v, label: M.voiceName(v, dubLang()) })), voiceNow());
    else if (page === 'subtitles') html = heading(t('subtitles')) +
      choose('source', t('subtitleSource'), M.sourceLabel(sourceNow(), tracks.tracks)) +
      `<button class="row" type="button" data-act="copy">${svg('copy')}<span class="label">${t('copyCaptions')}</span></button>` +
      (copied?.video === videoId() ? `<div class="copied" role="status">${esc(copyStatus(copied))}</div>` : '');
    else html = `<button class="row" type="button" role="switch" data-act="switch" aria-checked="${on}">${svg('voice')}` +
        `<span class="label">${t('voiceover')}</span><span class="switch"></span></button>${statusLine(s)}<div class="sep"></div>` +
        choose('lang', t('translateTo'), langLabel) + choose('voice', t('voice'), M.voiceName(voiceNow(), dubLang())) +
        `<div class="subtitle-row"><button class="row" type="button" role="switch" data-act="subs" aria-checked="${s.subs !== false}">${svg('captions')}` +
        `<span class="label">${t('translatedCaptions')}</span><span class="switch"></span></button>` +
        `<button class="row more" type="button" data-page="subtitles" aria-label="${t('captionSettings')}" title="${t('captionSettings')}">${svg('chev', '')}</button></div>` +
        '<div class="sep"></div>' +
        slider('volume', 'loud', t('voiceVolume'), s.volume ?? 1) + slider('duck', 'quiet', t('originalVolume'), s.duck ?? 0.2) +
        `<div class="sep"></div><button class="row" type="button" data-act="settings">${svg('gear')}<span class="label">${t('translatorStorage')}</span></button>`;
    const active = document.activeElement;
    const keep = panel.contains(active) && Object.entries(active.dataset).find(([key]) => ['page', 'act', 'set', 'pick'].includes(key));
    if (!focus && !languageChanged && active?.type === 'range' && panel.contains(active)) {   // dragging a slider: only the status changes
      const st = panel.querySelector('.status'), fresh = statusLine(s);
      if (st) st.outerHTML = fresh || ''; else if (fresh) panel.querySelector('.sep')?.insertAdjacentHTML('beforebegin', fresh);
      panel.querySelector('[data-act="switch"]')?.setAttribute('aria-checked', String(on));
      return placePanel();
    }
    if (!focus && html === drawn) return placePanel();   // drawn every second: only when it changed
    panel.innerHTML = html; drawn = html;
    placePanel();
    const target = focus ? (panel.querySelector('.opt[aria-checked="true"]') || panel.querySelector('.row, .head'))
      : keep && panel.querySelector(`[data-${keep[0]}="${CSS.escape(keep[1])}"]`);
    target?.focus({ preventScroll: true });
  }
  function onPanelClick(e) {
    const el = e.target.closest('button');
    if (!el) return;
    if (el.dataset.act === 'back') return back();
    if (el.dataset.act === 'switch') return act().then(() => drawPanel());
    if (el.dataset.act === 'retry') {
      el.disabled = true;
      return send({ type: 'dub-retry' }).then((s) => { el.disabled = false; if (s) render(s); });
    }
    if (el.dataset.act === 'settings') { closePanel(); return send({ type: 'open-settings' }); }
    if (el.dataset.act === 'copy') return copyCaptions();
    if (el.dataset.act === 'subs') {          // only hides or shows our subtitles: the captions still go to translation
      return send({ type: 'dub-set', subs: state.subs === false }).then((s) => { if (s) render(s); drawPanel(); });
    }
    if (el.dataset.page) { page = el.dataset.page; return drawPanel(true); }
    if (el.dataset.pick != null) {
      const v = el.dataset.pick, msg = page === 'lang' ? { lang: v } : page === 'source' ? { source: v, video: videoId() }
        : { voice: v, voiceLang: dubLang() };
      if (page === 'source' && v !== sourceNow()) copied = null;
      back();
      send({ type: 'dub-set', ...msg }).then((s) => { if (s) render(s); });
    }
  }
  // 0.29: the captions the dub would take, as text, into the clipboard (docs/spec/video-dub.md)
  async function writeClipboard(text) {
    try { await navigator.clipboard.writeText(text); return; } catch { /* the page lost focus or the click is too old */ }
    const ta = document.createElement('textarea');
    ta.value = text; ta.style.cssText = 'position:fixed;left:-9999px;top:0;opacity:0';
    document.body.appendChild(ta); ta.select();
    const ok = document.execCommand('copy'); ta.remove();
    if (!ok) throw Object.assign(new Error('Clipboard access denied'), { reason: msg('clipboardDenied') });
  }
  async function copyCaptions() {
    const video = videoId();
    copied = { video, message: msg('copying') }; drawPanel();
    const r = await send({ type: 'dub-copy', video });
    if (r?.text) {
      const name = tracks.tracks.find((t) => t.code === r.language && t.auto === r.auto)?.name || r.language;
      try {
        await writeClipboard(r.text);
        copied = { video, code: r.language, name, auto: r.auto, words: r.words };
      } catch (e) { copied = { video, message: msg('copyFailed', { reason: e.reason || e.message || String(e) }) }; }
    } else if (r?.error) copied = { video, message: msg('readCaptionsFailed') };
    else if (r?.whisper) copied = { video, message: msg('noCopyWhisper') };
    else copied = { video, message: r ? msg('noCaptions') : msg('extensionSilent') };
    drawPanel();
  }
  function onPanelInput(e) {
    const el = e.target;
    if (el.type !== 'range') return;
    el.style.setProperty('--v', pct(+el.value));
    el.parentElement.querySelector('output').textContent = pct(+el.value);
    send({ type: 'dub-set', [el.dataset.set]: +el.value });
  }
  function onPanelChange(e) { if (e.target.type === 'range') send({ type: 'dub-set', [e.target.dataset.set]: +e.target.value }).then((s) => s && render(s)); }

  // ---- state -----------------------------------------------------------------------------------------
  // off | preparing (no piece yet) | waiting (held for the audio reserve) | playing | paused | error (server down, dub off)
  function view(s) {
    if (!s?.on) return s?.server === 'down' ? 'error' : 'idle';
    if (s.status === 'waiting') return s.prep?.edges?.length ? 'waiting' : 'preparing';
    return s.status === 'paused' ? 'paused' : 'playing';
  }
  function buffered(s) {
    return t('buffered', { done: clock(Math.min(s.ahead || 0, s.need || 0)), total: clock(s.need || 180) });
  }
  function tipText(s) {
    const tip = (title, detail) => esc(t(title)) + '<small>' + esc(detail) + '</small>';
    const failure = voiceFailureMessage(s);
    if (failure) return tip('menuTitle', failure);
    switch (view(s)) {
      case 'idle': return tip('menuTitle', t('cloudTip', { language: VoiceOnUI.languageName(dubLang()) }));
      case 'error': return tip('serverOfflineTitle', t('startFromPopup'));
      case 'preparing': return tip('preparingDub', s.note || t('autoResume'));
      case 'waiting': return tip('waitingDub', s.note || buffered(s));
    }
    const p = s.prep || {};
    if (p.state && p.state !== 'ready' && p.edges?.length)
      return tip('dubOn', t('voicedProgress', { done: clock(voicedSeconds(p)), total: clock(p.edges.at(-1)) }));
    return tip('dubOn', t('playerControlHint'));
  }
  function render(s) {
    state = s || {};
    VoiceOnUI.setLanguage(state.uiLanguage);
    const v = view(state);
    const p = state.prep, frac = v === 'preparing' ? (p?.total ? Math.max(0.04, p.done / p.total) : 0.04)
      : v === 'waiting' && state.need ? Math.max(0.04, Math.min(1, state.ahead / state.need)) : 0.25;
    const label = tipText(state).replace(/<small>/g, '. ').replace(/<[^>]+>/g, '');
    for (const el of [btn, fab]) {
      if (!el?.isConnected) continue;
      el.lang = VoiceOnUI.language;
      el.dataset.state = s?.voiceFailure === 'error' ? 'error' : v;
      el.toggleAttribute('data-partial', s?.voiceFailure === 'partial');
      el.setAttribute('aria-label', label);
      el.setAttribute('aria-pressed', String(!!s?.on));
      const bar = el.querySelector('.bar');
      const len = el === btn ? BC : C;
      bar?.setAttribute('stroke-dashoffset', String(len * (1 - frac)));
    }
    if (tip) { tip.lang = VoiceOnUI.language; tip.innerHTML = tipText(state); }
    if (panel) drawPanel();
  }

  function retire() {
    clearInterval(timer); timer = null;
    document.removeEventListener('yt-navigate-finish', poll);
    closePanel(); hideTip(); btn?.remove(); fab?.remove(); btn = fab = null;
  }

  const logged = new Set();                         // errors of the panel go to the error log (area panel), once each
  async function poll() {
    try { await pollOnce(); } catch (e) {
      const m = String((e && e.stack) || e);
      if (!logged.has(m)) { logged.add(m); send({ type: 'log', area: 'panel', message: m }); }
    }
  }
  async function pollOnce() {
    if (!alive()) { retire(); return; }
    if (!isWatch()) { closePanel(); btn?.remove(); fab?.remove(); btn = fab = null; hideTip(); misses = 0; here = ''; return; }
    if (tracks.video && tracks.video !== videoId()) { tracks = { video: '', tracks: [] }; closePanel(); }   // another video
    style();
    if (mount()) { misses = 0; fab?.remove(); fab = null; }
    else if (++misses >= 3) buildFab();               // three seconds without a control bar: Shorts or another layout
    const s = await send({ type: 'get-state', tabCheck: true });
    if (s) render(s);
    // a video the dub was on for is dubbed again when it is shown: say which video this visible tab shows
    const id = videoId();
    if (id && document.visibilityState !== 'hidden' && here !== id) {
      here = id;
      const r = await send({ type: 'dub-here', video: id });
      if (r) render(r);
    }
  }
  let here = '';
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') here = ''; else poll(); });

  timer = setInterval(poll, 1000); poll();
  document.addEventListener('yt-navigate-finish', poll);
  window.__voiceOnFab = { alive };
})();
