if (VoiceOnUI.publicVideo) $('#ui-language option[value="ru"]')?.remove();

function ukVoice(s) {
  const available = s.serverVoices?.uk || [];
  const voice = s.dubVoices?.uk;
  return available.includes(voice) ? voice : available[0];
}
$('#uk-engine').onchange = async e => {
  const preset = ukVoice(state)?.split(':')[1];
  if (preset) await send({type:'dub-set', voiceLang:'uk', voice:e.target.value + ':' + preset});
};

const serviceDescription = 'dubService', settingsHeading = '#video-settings';
const route = () => location.hash === '#settings' ? 'video' : 'home';
let settings = null, loadingSettings = null, nextSettingsTry = 0;
let refreshSettingsLabels = () => {};
let focusTranslator = route() === 'video';
$('#change-translator').onclick = () => { focusTranslator = true; };
function refreshLabels() {
  refreshSettingsLabels();
  $('#config-error').textContent = t('configFailed');
}
function renderProduct(s, ready, home) {
  const watch = /^https:\/\/www\.youtube\.com\/(?:watch(?:\?|$)|shorts\/|embed\/)/.test(tabUrl);
  $('#video-home').hidden = !home || !ready;
  $('#video-prefs').hidden = home || !ready;
  $('#snippet').textContent = t(watch ? 'openInPlayer' : 'videoHelp');
  $('#youtube-link').hidden = watch;
  renderDub(watch ? s.dub : null);
  const engine = ukVoice(s);
  $('#uk-engine-row').hidden = !ready || !engine || !s.serverVoices.uk.some(v => v.startsWith('qwen-uk:'));
  if (engine) $('#uk-engine').value = engine.split(':')[0];
  syncSettings(s.server);
  if (!home && ready) refreshModels();
}
function renderDub(d) {
  const line = $('#dub-line');
  line.hidden = !d?.on || (d.tabId != null && d.tabId !== tabId);
  $('#change-translator').hidden = line.hidden || !d?.canChangeTranslator;
  const source = $('#dub-source');
  source.hidden = line.hidden || !d?.captions;
  source.textContent = source.hidden ? '' : t('captionOrigin', { source: d.captions });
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
// Fetch the configuration only on the video settings screen. A reconnect invalidates its draft and credentials.
async function syncSettings(server) {
  if (server !== 'ok') {
    if (settings || loadingSettings) $('#tr-key').value = '';
    refreshSettingsLabels = () => {};
    modelSupport = false;
    $('#model-section').hidden = true;
    settings = null; loadingSettings = null; nextSettingsTry = 0;
    $('#synthesis-row').hidden = $('#tr-row').hidden = $('#cache-row').hidden = $('#cache-error').hidden = $('#config-error').hidden = true;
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
  initSynthesis(settings);
  initCache(settings);
  if (focusTranslator && route() === 'video') {
    focusTranslator = false;
    $('#tr-kind').focus({preventScroll: true});
    // Keep the source and storage controls together when opened from the player.
    const limit = $('#cache-gb').getBoundingClientRect().bottom - innerHeight;
    if (limit > 0) window.scrollBy(0, Math.min(limit + 4, Math.max(0, $('#yt-captions').getBoundingClientRect().top - 8)));
  }
}
const presets = {
  local: { base_url: 'http://127.0.0.1:3620/v1', model: 'gemma' },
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
  const status = $('#tr-status'), save = $('#tr-save'), managed = $('#managed');
  refreshSettingsLabels = () => { describe(); drawCache(config.dub_cache); };
  const captions = $('#yt-captions'), draft = $('#yt-translate');
  if (VoiceOnUI.storeVideo) {
    config.youtube_captions = true;
    captions.closest('label').hidden = true;
  }
  captions.checked = config.youtube_captions !== false;
  draft.checked = config.youtube_translate !== false;
  const api = k => k === 'local' || k === 'openai';
  const choice = k => api(k) ? 'local' : k;
  const loopback = url => url && /^(localhost|\[::1\]|127\.\d+\.\d+\.\d+)$/.test(url.hostname);
  const hidden = k => !['local', 'claude', 'chatgpt'].includes(choice(k));
  let keyOrigin = null;
  const flagsChanged = () => captions.checked !== (config.youtube_captions !== false) ||
    draft.checked !== (config.youtube_translate !== false);
  const busy = value => {
    for (const control of [kind, address, model, key, save, managed, captions]) control.disabled = value;
    draft.disabled = value || !captions.checked;
  };
  function describe() {
    const k = kind.value, url = endpoint(address.value.trim());
    const saved = config.translator;
    const current = $('#tr-current');
    current.hidden = !hidden(saved.kind);
    $('#yt-whisper').hidden = captions.checked;
    draft.disabled = captions.disabled || !captions.checked;
    const prompt = kind.querySelector('option[value=""]');
    if (prompt) prompt.textContent = t('chooseTranslator');
    current.textContent = current.hidden ? '' : t('activeProvider', {provider: ({
      claude:'Claude Code', chrome:'Chrome Translator', agent:'MCP', groq:'Groq'
    })[saved.kind] || saved.kind});
    const sameKey = k === 'local' && api(saved.kind) && saved.has_key && url &&
      url.origin === endpoint(saved.base_url)?.origin;
    $('#chatgpt-open').hidden = k !== 'chatgpt';
    save.hidden = k === 'chatgpt' && saved.kind !== k;
    let hint = k === 'chatgpt' ? t('chatgptHint') + (saved.kind === k ? ' · ' + saved.model : '') : k === 'claude' ? t('claudeHint') : '';
    if (k === 'local') {
      hint = !url ? t('urlHint')
        : loopback(url) ? t('localHint')
        : t('remoteHint', { origin: url.origin });
      if (api(saved.kind) && saved.has_key && !sameKey)
        hint += ' ' + t('keyRemoved');
    }
    const builtIn = k === 'local' && managed.checked;
    $('#managed-row').hidden = k !== 'local' || !modelSupport;
    $('#tr-hint').textContent = builtIn ? t('managedHint') : hint;
    $('#tr-fields').hidden = builtIn || k !== 'local';
    key.placeholder = sameKey ? t('savedKey') : t('optionalKey');
  }
  function fill() {
    const saved = config.translator;
    managed.checked = kind.value === 'local' && !!saved.managed;
    const values = kind.value === choice(saved.kind) && !saved.managed ? saved : presets[kind.value];
    address.value = values?.base_url || '';
    model.value = values?.model || '';
    key.value = ''; keyOrigin = null; showMessage(status);
    save.disabled = !kind.value;
    describe();
  }
  kind.querySelector('option[value=""]')?.remove();
  if (hidden(config.translator.kind)) {
    const prompt = new Option('', '');
    prompt.disabled = prompt.hidden = true;
    kind.prepend(prompt);
    kind.value = '';
  } else kind.value = choice(config.translator.kind);
  busy(false); fill();
  $('#tr-row').hidden = false;
  kind.onchange = fill;
  captions.onchange = draft.onchange = managed.onchange = () => {
    save.disabled = !kind.value && !flagsChanged();
    showMessage(status); describe();
  };
  address.oninput = () => {
    const url = endpoint(address.value.trim());
    if (key.value && url && url.origin !== keyOrigin) { key.value = ''; keyOrigin = null; }
    showMessage(status); describe();
  };
  model.oninput = () => { showMessage(status); };
  key.oninput = () => { keyOrigin = endpoint(address.value.trim())?.origin; showMessage(status); };
  save.onclick = async () => {
    const k = kind.value;
    const builtIn = k === 'local' && managed.checked;
    if (!builtIn && presets[k] && !endpoint(address.value.trim())) {
      showMessage(status, 'invalidUrl'); address.focus(); return;
    }
    const translator = { kind: k };
    if (builtIn) translator.managed = true;
    else if (presets[k]) Object.assign(translator, { base_url: address.value.trim(), model: model.value.trim() });
    else if (k === config.translator.kind && config.translator.model) translator.model = config.translator.model;
    if (k === 'local' && !builtIn) {
      const url = endpoint(translator.base_url);
      const saved = config.translator;
      const same = api(saved.kind) && !saved.managed && url.origin === endpoint(saved.base_url)?.origin;
      translator.kind = same ? saved.kind : loopback(url) ? 'local' : 'openai';
      translator.api_key = key.value.trim();
    }
    busy(true); showMessage(status, 'saving');
    const result = await send({ type: 'set-config', ...(k && k !== 'chatgpt' ? {translator} : {}),
      youtube_captions: captions.checked, youtube_translate: draft.checked }).catch(() => null);
    if (settings !== config) return;
    busy(false);
    if (!result?.translator) {
      showMessage(status, 'saveFailed', { reason: result?.reason || result?.error || msg('noServerReply') });
      return;
    }
    if (builtIn) refreshModels(true);
    config.youtube_captions = captions.checked;
    config.youtube_translate = draft.checked;
    if (!k) { save.disabled = true; showMessage(status, 'saved'); return; }
    config.translator = result.translator;
    kind.querySelector('option[value=""]')?.remove();
    kind.value = choice(result.translator.kind);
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
function initSynthesis(config) {
  const sel = $('#synthesis-mode'), error = $('#synthesis-error');
  const supportsSteps = Number.isInteger(config.dub_steps) || config.dub_steps === 'auto';
  sel.querySelector('[value="auto"]').hidden = !config.adaptive_supported;
  const currentMode = () => config.dub_steps === 'auto' ? 'auto' :
    config.dub_steps === 8 ? 'trial' : config.fast_dub ? 'fast' : 'normal';
  sel.querySelector('[value="trial"]').disabled = !supportsSteps;
  $('#synthesis-row').hidden = typeof config.fast_dub !== 'boolean'; // earlier companion
  sel.value = currentMode();
  sel.disabled = false;
  error.hidden = true;
  sel.onchange = async () => {
    const steps = { auto: 'auto', normal: 32, fast: 16, trial: 8 }[sel.value];
    sel.disabled = true;
    error.hidden = true;
    const update = supportsSteps ? { dub_steps: steps } : { fast_dub: steps === 16 };
    const result = await send({ type: 'set-config', ...update }).catch(() => null);
    if (settings !== config) return;
    if (supportsSteps ? result?.dub_steps === steps : result?.fast_dub === (steps === 16)) {
      config.dub_steps = result.dub_steps;
      config.fast_dub = result.fast_dub;
    } else {
      error.textContent = t('synthesisError');
      error.hidden = false;
    }
    sel.value = currentMode();
    sel.disabled = false;
  };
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
let modelSupport = false, lastModels = '', pollModels, modelRequest = 0;
const modelNames = {omni:'OmniVoice', qwen:'Qwen3 Ukrainian', whisper:'Whisper large-v3', gemma:'Gemma 4 12B'};
async function refreshModels(force = false, id, action) {
  if (!force && pollModels) return;
  clearTimeout(pollModels);
  const serial = ++modelRequest;
  pollModels = -1;
  const data = await send({type:'models', id, action}).catch(() => null);
  if (serial !== modelRequest) return;
  const error = $('#model-error');
  if (action) {
    error.hidden = !!data?.models;
    if (!error.hidden) showMessage(error, 'modelBusy');
  }
  if (data?.models && route() === 'video' && state?.server === 'ok') {
    modelSupport = true;
    $('#model-section').hidden = false;
    $('#managed-row').hidden = $('#tr-kind').value !== 'local';
    if (VoiceOnUI.storeVideo) data.models = data.models.filter(m => m.id !== 'whisper');
    const stamp = VoiceOnUI.language + JSON.stringify(data.models);
    if (force || stamp !== lastModels) {
      lastModels = stamp;
      $('#model-list').replaceChildren(...data.models.map(modelRow));
    }
    const downloading = data.models.some(m => m.state === 'downloading');
    pollModels = setTimeout(() => {
      pollModels = null;
      if (route() === 'video' && state?.server === 'ok') refreshModels();
    }, downloading ? 800 : 4000);
  } else {
    pollModels = null;
    if (!data?.models && !action) $('#model-section').hidden = true;
  }
}

function modelRow(m) {
  const row = document.createElement('div');
  row.className = 'model-entry';
  row.dataset.model = m.id;
  const info = document.createElement('div');
  const label = document.createElement('strong');
  label.textContent = m.shared && m.id === 'gemma' ? t('modelRuntime') : modelNames[m.id];
  const detail = document.createElement('div');
  detail.className = 'muted';
  const size = new Intl.NumberFormat(VoiceOnUI.language, {style:'unit', unit:m.size < 1e9 ? 'megabyte' : 'gigabyte',
    maximumFractionDigits:1}).format(m.size / (m.size < 1e9 ? 1e6 : 1e9));
  const status = {required:'modelRequired', installed:'modelInstalled', available:'modelAvailable',
    missing:'modelMissing', failed:m.error === 'space' ? 'modelSpace' : 'modelFailed'};
  const downloading = m.state === 'downloading';
  const description = downloading ? m.progress + '%' : t(status[m.state]);
  detail.textContent = [size, description, m.shared && t('modelShared')].filter(Boolean).join(' · ');
  info.append(label, detail);
  row.append(info);
  if (downloading) {
    const progress = document.createElement('progress');
    progress.max = 100; progress.value = m.progress;
    progress.setAttribute('aria-label', label.textContent);
    info.append(progress);
  } else if (m.removable || ['failed','available'].includes(m.state)) {
    const remove = m.removable && m.state === 'installed';
    const button = document.createElement('button');
    button.type = 'button';
    button.className = remove ? 'link' : 'save';
    button.textContent = t(remove ? 'modelRemove' : m.state === 'failed' ? 'modelRetry' : 'modelDownload');
    button.onclick = async () => {
      if (remove && !confirm(t('modelConfirm', {name:label.textContent}))) return;
      button.disabled = true;
      await refreshModels(true, m.id, remove ? 'remove' : 'download');
      button.disabled = false;
    };
    row.append(button);
  }
  return row;
}

connectPopup({ languageChanged: () => { refreshLabels(); if (modelSupport) refreshModels(true); } });
