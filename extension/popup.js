// VoiceOn popup: a view over the state the service worker keeps. Every control sends one message.
const { t, msg, format } = VoiceOnUI;
const $ = (s) => document.querySelector(s);
let tabId = null, tabUrl = '', tabTitle = '', onWatch = false;

// ---- a mock for looking at the popup outside Chrome (popup.html?demo=playing|idle|down|done) -------
if (!globalThis.chrome?.runtime?.id) {
  const mode = new URLSearchParams(location.search).get('demo') || 'playing';
  const demo = {
    idle: { status: 'idle', server: 'ok', count: 0, index: 0, rate: 1, volume: 0.8 },
    down: { status: 'idle', server: 'down', count: 0, index: 0, rate: 1, volume: 0.8 },
    starting: { status: 'idle', server: 'loading', starting: true, count: 0, index: 0, rate: 1, volume: 0.8 },
    playing: { status: 'playing', server: 'ok', count: 48, index: 11, t: 6.2, d: 14.8, rate: 1.25, volume: 0.8, tabId: 1, lang: 'auto', currentLang: 'en', rateLang: 'en', serverLangs: ['ru', 'en'], voices: { ru: 'omnivoice:male, low pitch', en: 'omnivoice:female, middle-aged' },
      serverVoices: { ru: [...['female, middle-aged', 'female, young adult', 'male, middle-aged', 'male, low pitch', 'male, young adult', 'female, elderly', 'male, elderly'].map((v) => 'omnivoice:' + v), 'aidar', 'baya', 'kseniya', 'eugene', 'xenia'],
        en: ['omnivoice:female, middle-aged', 'omnivoice:male, low pitch', ...Array.from({ length: 118 }, (_, i) => `en_${i}`)] },
      defaultVoices: { ru: 'xenia', en: 'en_0' },
      title: 'How local speech synthesis works on a CPU',
      current: 'VoiceOn reads each paragraph aloud using a voice on your computer. You can pause here and resume when you are ready.' },
    done: { status: 'done', server: 'ok', count: 48, index: 47, rate: 1, volume: 0.8, title: 'How local speech synthesis works on a CPU', current: '' },
  };
  const dubDemo = { on: true, status: 'waiting', title: 'Lecture 3: Attention', note: '', ahead: 74, need: 180 };
  for (const k of Object.keys(demo)) demo[k].dub = mode === 'dub' ? dubDemo : { on: false };
  demo.dub = { ...demo.idle, dub: dubDemo };
  const demoConfig = { translator: { kind: 'local', base_url: 'http://127.0.0.1:3620/v1', model: 'gemma', has_key: false },
    dub_cache: { limit_gb: 5, used_bytes: 1.3 * 1024 ** 3 } };
  globalThis.chrome = { runtime: { id: 'demo', sendMessage: async (m) => {
    if (m.type === 'get-config') return demoConfig;
    if (m.type === 'set-ui-language') demo[mode].uiLanguage = m.language;
    return demo[mode];
  }, onMessage: { addListener() {} } },
    tabs: { query: async () => [{ id: 1, url: mode === 'watch' ? 'https://www.youtube.com/watch?v=x' : 'https://example.com/' }] } };
  if (mode === 'watch') demo.watch = demo.idle;
}

const send = (msg) => chrome.runtime.sendMessage({ to: 'bg', ...msg });
const NAMES = { xenia: 'Xenia', baya: 'Baya', kseniya: 'Kseniya', aidar: 'Aidar', eugene: 'Eugene' };
function voiceOptions(list) {
  const omni = list.filter((v) => v.startsWith('omnivoice:')), other = list.filter((v) => !v.startsWith('omnivoice:'));
  const group = (label, items, name) => {
    const g = document.createElement('optgroup'); g.label = label;
    items.forEach((v) => g.appendChild(new Option(name(v), v))); return g;
  };
  return [omni.length && group('OmniVoice', omni, VoiceOnMenu.voiceName),
    other.length && group('Silero', other, (v) => NAMES[v] || (/^en_\d+$/.test(v) ? t('voiceNumber', { number: Number(v.slice(3)) + 1 }) : v))].filter(Boolean);
}

const rateText = (rate) => `${Number((+rate).toFixed(2)).toLocaleString(VoiceOnUI.language)}×`;
const fmt = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
const route = () => ({ '#settings': 'video', '#preferences': 'reading' }[location.hash] || 'reader');
let state = null, voiceKey = '', startingRequest = false;
let settings = null, loadingSettings = null, nextSettingsTry = 0;
let refreshSettingsLabels = () => {};
let focusTranslator = route() === 'video';

function showMessage(el, key, args) {
  el.voiceOnMessage = key ? msg(key, args) : '';
  el.textContent = format(el.voiceOnMessage);
}

function setSlider(id, value, format) {
  const input = $(`#${id}`);
  input.value = value;
  $(`#${id}-v`).textContent = format(value);
}

function renderVoices(s) {
  const list = s.serverVoices || {};
  const key = JSON.stringify([VoiceOnUI.language, list]);
  for (const lang of ['ru', 'en']) {
    const options = list[lang] || [];
    const select = $(`#voice-${lang}`);
    if (key !== voiceKey) select.replaceChildren(...voiceOptions(options));
    if (options.length) {
      const preferred = s.voices?.[lang];
      select.value = options.includes(preferred) ? preferred : (s.defaultVoices?.[lang] || options[0]);
    }
    $(`#defaults-${lang}`).hidden = !options.length;
    setSlider(`rate-${lang}`, s.rates?.[lang] ?? 1, rateText);
  }
  voiceKey = key;
  $('#reading-language').value = s.lang || 'auto';
  $('#reading-language option[value="en"]').disabled = !list.en?.length;
}

function render(s) {
  if (!s) return;
  const previousLanguage = VoiceOnUI.language;
  VoiceOnUI.setLanguage(s.uiLanguage);
  if (!state || previousLanguage !== VoiceOnUI.language) {
    VoiceOnUI.translateDocument(document);
    $('#ui-language').value = VoiceOnUI.language;
    refreshSettingsLabels();
    for (const id of ['start-status', 'cache-error', 'tr-status']) {
      const el = $('#' + id);
      el.textContent = format(el.voiceOnMessage);
    }
    $('#config-error').textContent = t('configFailed');
  }
  state = s;
  const screen = route(), ready = s.server === 'ok';
  const starting = startingRequest || s.starting || s.server === 'loading';
  document.body.dataset.status = s.status;
  document.body.dataset.server = s.server;
  $('#server-label').textContent = { ok: t('serverReady'), loading: t('loadingVoices'), down: t('disconnected') }[s.server] || t('connecting');
  $('#notice').hidden = ready || s.server === 'unknown';
  $('#notice-title').textContent = starting ? t('preparingVoices') : t('serverDown');
  $('#notice-description').textContent = starting
    ? t('waitVoices')
    : t('localSpeech');
  $('#start').hidden = starting;
  $('#start').disabled = starting;
  $('#setup').hidden = starting;

  const active = ['playing', 'paused', 'loading'].includes(s.status);
  const ownsReading = s.tabId === tabId && (!s.pageUrl || !tabUrl || s.pageUrl === tabUrl);
  const reading = active || (s.count > 0 && ownsReading && !onWatch);
  const watchIdle = onWatch && !active;
  document.body.toggleAttribute('data-reading', active && screen === 'reader');
  $('#reader').hidden = screen !== 'reader' || (!ready && !active);
  $('#reader-nav').hidden = screen !== 'reader';
  $('#preferences-view').hidden = screen === 'reader';
  $('#reading-prefs').hidden = screen !== 'reading' || !ready;
  $('#video-prefs').hidden = screen !== 'video' || !ready;
  for (const [name, id] of [['reading', 'reading-settings'], ['video', 'video-settings']]) {
    const link = $(`#${id}`);
    if (screen === name) link.setAttribute('aria-current', 'page'); else link.removeAttribute('aria-current');
  }
  $('#title').textContent = reading ? (s.title || t('pageReader')) : watchIdle ? t('videoDubbing') : (tabTitle || t('pageReader'));
  const snippet = watchIdle ? t('openInPlayer')
    : reading ? s.result || s.current || (s.status === 'loading' ? t('preparingText') : '') : '';
  $('#snippet').textContent = snippet;
  $('#snippet').hidden = !snippet;
  $('#transport').hidden = $('#playback').hidden = watchIdle;
  $('#read-selection').hidden = onWatch || !ready;
  $('#progress').hidden = !reading || !s.count;
  const frac = s.count ? (s.index + (s.d ? Math.min(1, s.t / s.d) : 0)) / s.count : 0;
  $('#fill').style.width = `${(s.status === 'done' ? 1 : frac) * 100}%`;
  $('#counter').textContent = t('paragraphOf', { current: s.index + 1, total: s.count });
  $('#clock').textContent = s.d ? `${fmt(s.t)} / ${fmt(s.d)}` : '';
  const playing = s.status === 'playing' || s.status === 'loading';
  $('#play-glyph').setAttribute('href', playing ? '#i-pause' : '#i-play');
  $('#play-label').textContent = playing ? t('pause') : (s.status === 'paused' ? t('resume') : t('readPage'));
  // The offscreen player may already have audio when the local service goes away.
  const cachedPlayback = playing || (s.status === 'paused' && s.playId && !s.stalled);
  $('#play').disabled = watchIdle || (!ready && !cachedPlayback);
  $('#prev').hidden = $('#next').hidden = !reading || !s.count;
  $('#prev').disabled = !ready || !s.count || s.index === 0;
  $('#next').disabled = !ready || !s.count || s.index >= s.count - 1;

  // A speed change on the reader applies to the language currently heard.
  const lang = VoiceOnUI.languageName(s.rateLang);
  $('#rate-language').textContent = (s.serverLangs || []).length > 1 && lang ? lang : '';
  $('#rate').title = lang ? t('speedFor', { language: lang }) : t('readingSpeed');
  $('#rate').setAttribute('aria-label', $('#rate').title);
  setSlider('rate', s.rate, rateText);
  setSlider('volume', s.volume, (v) => `${Math.round(v * 100)}%`);
  if (screen === 'reading' && ready) renderVoices(s);
  renderDub(watchIdle ? s.dub : null);
  $('#error').hidden = !s.error || watchIdle;
  $('#error').textContent = s.error || '';
  $('#here').hidden = onWatch || !ready || !(active && tabId && !ownsReading);
  syncSettings(s.server);
}

function renderDub(d) {
  const line = $('#dub-line');
  line.hidden = !d?.on || (d.tabId != null && d.tabId !== tabId);
  if (line.hidden) return;
  if (d.voiceUnavailable) {
    line.textContent = t('videoRequiresGPU');
  } else if (d.voiceFailure) {
    const result = d.voiceFailure === 'partial' ? t('phrasesReady', d) : t('voiceoverFailed');
    line.textContent = t('retryFromMenu', { result });
  } else {
    line.textContent = d.status === 'waiting' ? d.note || t('preparingProgress', { done: fmt(Math.min(d.ahead || 0, d.need || 0)), total: fmt(d.need || 180) })
      : d.status === 'paused' ? t('dubPaused') : t('dubOn');
  }
}

async function init() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  tabId = tab?.id ?? null;
  tabUrl = (tab?.url || '').split('#')[0];
  tabTitle = /^(https?|file):/.test(tab?.url || '') ? tab.title || '' : '';
  onWatch = /^https:\/\/(?:www\.|m\.)?youtube\.com\/(?:watch(?:\?|$)|shorts\/|embed\/)/.test(tab?.url || '');
  chrome.runtime.onMessage.addListener((m) => { if (m.to === 'popup' && m.type === 'state') render(m.state); });
  render(await send({ type: 'get-state' }));
  setInterval(() => send({ type: 'check-server' }).catch(() => {}), 3000);

  window.addEventListener('hashchange', () => {
    focusTranslator = false;
    render(state);
    window.scrollTo(0, 0);
    const destination = {reader: '#open-settings', reading: '#reading-settings', video: '#video-settings'};
    $(destination[route()]).focus({preventScroll: true});
  });
  $('#play').onclick = () => send({ type: 'toggle', tabId }).then(render);
  $('#read-selection').onclick = () => send({ type: 'read-selection', tabId }).then(render);
  $('#prev').onclick = () => send({ type: 'prev' }).then(render);
  $('#next').onclick = () => send({ type: 'next' }).then(render);
  $('#here').onclick = () => send({ type: 'start', tabId }).then(render);
  $('#server').onclick = () => send({ type: 'check-server' });
  if (/^[a-p]{32}$/.test(chrome.runtime.id)) $('#host-install').textContent = `sh native/install.sh ${chrome.runtime.id}`;
  $('#start').onclick = async () => {
    if (startingRequest) return;
    startingRequest = true; render(state);
    $('#start-status').hidden = $('#host-missing').hidden = true;
    const r = await send({ type: 'start-server' }).catch((e) => ({ ok: false, message: e.message }));
    startingRequest = false; render(state);
    if (r?.ok) {
      await send({ type: 'check-server' });
    } else {
      $('#host-missing').hidden = !r?.missingHost;
      $('#start-status').hidden = !!r?.missingHost;
      showMessage($('#start-status'), 'startFailed', { reason: r?.reason || r?.message || msg('noReply') });
    }
  };
  for (const lang of ['ru', 'en']) {
    $(`#voice-${lang}`).onchange = (e) => send({ type: 'set-voice', lang, voice: e.target.value }).then(render);
    $(`#rate-${lang}`).oninput = (e) => {
      setSlider(`rate-${lang}`, e.target.value, rateText);
      send({ type: 'set-rate', lang, rate: +e.target.value });
    };
  }
  $('#ui-language').onchange = (e) => send({ type: 'set-ui-language', language: e.target.value }).then(render);
  $('#reading-language').onchange = (e) => send({ type: 'set-lang', lang: e.target.value }).then(render);
  $('#rate').oninput = (e) => { setSlider('rate', e.target.value, rateText); send({ type: 'set-rate', rate: +e.target.value }); };
  $('#volume').oninput = (e) => { $('#volume-v').textContent = `${Math.round(e.target.value * 100)}%`; send({ type: 'set-volume', volume: +e.target.value }); };
  document.addEventListener('keydown', (e) => {
    if (route() !== 'reader' || $('#reader').hidden || $('#transport').hidden || e.defaultPrevented ||
        e.target.closest('button, input, select, textarea, a, summary, [contenteditable]')) return;
    if (e.code === 'Space') { e.preventDefault(); $('#play').click(); }
    if (e.key === 'ArrowLeft' && !$('#prev').hidden) $('#prev').click();
    if (e.key === 'ArrowRight' && !$('#next').hidden) $('#next').click();
  });
}

// Fetch the configuration only on the video settings screen. A reconnect invalidates its draft and credentials.
async function syncSettings(server) {
  if (server !== 'ok') {
    if (settings || loadingSettings) $('#tr-key').value = '';
    refreshSettingsLabels = () => {};
    settings = null; loadingSettings = null; nextSettingsTry = 0;
    $('#tr-row').hidden = $('#cache-row').hidden = $('#cache-error').hidden = $('#config-error').hidden = true;
    return;
  }
  if (route() !== 'video' || settings || loadingSettings || Date.now() < nextSettingsTry) return;
  const request = send({ type: 'get-config' }).catch(() => null);
  loadingSettings = request;
  const result = await request;
  if (loadingSettings !== request) return;
  loadingSettings = null;
  if (!result?.translator || !result?.dub_cache) {
    nextSettingsTry = Date.now() + 3000;
    $('#config-error').textContent = t('configFailed');
    $('#config-error').hidden = false;
    return;
  }
  settings = result;
  $('#config-error').hidden = true;
  initTranslator(settings);
  initCache(settings);
  if (focusTranslator && route() === 'video') {
    focusTranslator = false;
    $('#tr-kind').focus({preventScroll: true});
  }
}
const presets = {
  local: { base_url: 'http://127.0.0.1:3620/v1', model: 'gemma' },
  openai: { base_url: 'https://api.openai.com/v1', model: 'gpt-4.1-mini' },
};

function endpoint(value) {
  try {
    const url = new URL(value);
    if (['https:', 'http:'].includes(url.protocol) && !url.username && !url.password) return url;
  } catch { /* incomplete address while editing */ }
  return null;
}

function initTranslator(config) {
  const kind = $('#tr-kind'), address = $('#tr-url'), model = $('#tr-model'), key = $('#tr-key');
  const status = $('#tr-status'), save = $('#tr-save');
  refreshSettingsLabels = () => { describe(); drawCache(config.dub_cache); };
  let keyOrigin = null;
  const busy = (value) => { for (const control of [kind, address, model, key, save]) control.disabled = value; };
  function describe() {
    const k = kind.value, url = endpoint(address.value.trim());
    const saved = config.translator;
    const sameKey = k === 'openai' && saved.kind === k && saved.has_key && url &&
      url.origin === endpoint(saved.base_url)?.origin;
    const hints = { claude: t('claudeHint'),
      groq: t('groqHint'),
      agent: t('agentHint') };
    let hint = hints[k];
    if (k === 'local' || k === 'openai') {
      const loopback = url && /^(localhost|\[::1\]|127\.\d+\.\d+\.\d+)$/.test(url.hostname);
      hint = !url ? t('urlHint')
        : loopback ? t('localHint')
        : t('remoteHint', { origin: url.origin });
      if (k === 'openai' && saved.kind === k && saved.has_key && !sameKey)
        hint += ' ' + t('keyRemoved');
    }
    $('#tr-hint').textContent = hint;
    $('#tr-fields').hidden = !(k === 'local' || k === 'openai');
    $('#tr-key-row').hidden = k !== 'openai';
    key.placeholder = sameKey ? t('savedKey') : '';
  }
  function fill() {
    const saved = config.translator;
    const values = kind.value === saved.kind ? saved : presets[kind.value];
    address.value = values?.base_url || '';
    model.value = values?.model || '';
    key.value = ''; keyOrigin = null; showMessage(status);
    describe();
  }
  kind.value = config.translator.kind;
  fill(); busy(false);
  $('#tr-row').hidden = false;
  kind.onchange = fill;
  address.oninput = () => {
    const url = endpoint(address.value.trim());
    if (key.value && url && url.origin !== keyOrigin) { key.value = ''; keyOrigin = null; }
    showMessage(status); describe();
  };
  model.oninput = () => { showMessage(status); };
  key.oninput = () => { keyOrigin = endpoint(address.value.trim())?.origin; showMessage(status); };
  save.onclick = async () => {
    const k = kind.value;
    if (presets[k] && !endpoint(address.value.trim())) {
      showMessage(status, 'invalidUrl'); address.focus(); return;
    }
    const translator = { kind: k };
    if (presets[k]) Object.assign(translator, { base_url: address.value.trim(), model: model.value.trim() });
    else if (k === config.translator.kind && config.translator.model) translator.model = config.translator.model;
    if (k === 'openai') translator.api_key = key.value.trim();
    busy(true); showMessage(status, 'saving');
    const result = await send({ type: 'set-config', translator }).catch(() => null);
    if (settings !== config) return;
    busy(false);
    if (!result?.translator) {
      showMessage(status, 'saveFailed', { reason: result?.reason || result?.error || msg('noServerReply') });
      return;
    }
    config.translator = result.translator;
    kind.value = result.translator.kind;
    fill(); showMessage(status, 'saved');
  };
}

const gb = (amount, digits = 0) => t('gigabytes', { amount: Number(amount).toLocaleString(VoiceOnUI.language,
  { minimumFractionDigits: digits, maximumFractionDigits: digits }) });
function drawCache(dc) {
  const sel = $('#cache-gb');
  if (![...sel.options].some((o) => +o.value === dc.limit_gb)) sel.add(new Option('', dc.limit_gb));
  for (const option of sel.options) option.textContent = gb(option.value);
  sel.value = String(dc.limit_gb);
  $('#cache-used').textContent = t('cacheUsed', { amount: gb(dc.used_bytes / 1024 ** 3, dc.used_bytes < 10 * 1024 ** 3 ? 1 : 0) });
}
function initCache(config) {
  const sel = $('#cache-gb'), error = $('#cache-error');
  drawCache(config.dub_cache);
  sel.disabled = false; error.hidden = true; $('#cache-row').hidden = false;
  sel.onchange = async () => {
    const limit = +sel.value;
    sel.disabled = true; error.hidden = true;
    const result = await send({ type: 'set-config', dub_cache_gb: limit }).catch(() => null);
    if (settings !== config) return;
    if (result?.dub_cache) config.dub_cache = result.dub_cache;
    else {
      showMessage(error, 'cacheFailed', { reason: result?.reason || result?.error || msg('noServerReply') });
      error.hidden = false;
    }
    drawCache(config.dub_cache);
    sel.disabled = false;
  };
}
init();
