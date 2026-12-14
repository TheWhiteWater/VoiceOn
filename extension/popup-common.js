// Shared connection, navigation and interface language for both local speech tools.
const { t, msg, format } = VoiceOnUI;
const $ = selector => document.querySelector(selector);
const send = message => chrome.runtime.sendMessage({ to: 'bg', ...message });
const fmt = seconds => Math.floor(seconds / 60) + ':' + String(Math.floor(seconds % 60)).padStart(2, '0');
let state = null, tabId = null, tabUrl = '', tabTitle = '', startingRequest = false;
function showMessage(el, key, args) {
  el.voiceOnMessage = key ? msg(key, args) : '';
  el.textContent = format(el.voiceOnMessage);
}

function render(s) {
  if (!s) return;
  const previousLanguage = VoiceOnUI.language;
  VoiceOnUI.setLanguage(s.uiLanguage);
  if (!state || previousLanguage !== VoiceOnUI.language) {
    VoiceOnUI.translateDocument(document);
    $('#ui-language').value = VoiceOnUI.language;
    for (const el of document.querySelectorAll('[role="status"], [role="alert"]')) {
      if (el.voiceOnMessage) el.textContent = format(el.voiceOnMessage);
    }
    popupOptions.languageChanged?.();
  }
  state = s;
  const ready = s.server === 'ok', home = route() === 'home';
  const starting = startingRequest || s.starting || s.server === 'loading';
  document.body.dataset.status = s.status || 'idle';
  document.body.dataset.server = s.server;
  $('#server-label').textContent = { ok: t($('#server').dataset.readyLabel || 'serverReady'), loading: t('loadingVoices'), down: t('disconnected') }[s.server] || t('connecting');
  $('#notice').hidden = ready || s.server === 'unknown';
  $('#notice-title').textContent = starting ? t('preparingVoices') : t('serverDown');

  $('#notice-description').textContent = starting ? t('waitVoices') : t(serviceDescription);
  $('#start').hidden = starting;
  $('#start').disabled = starting;
  $('#setup').hidden = starting;

  $('#reader-nav').hidden = !home;
  $('#preferences-view').hidden = home;
  renderProduct(s, ready, home);
}

let popupOptions;
async function connectPopup(options = {}) {
  popupOptions = options;
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  tabId = tab?.id ?? null;
  tabUrl = (tab?.url || '').split('#')[0];
  tabTitle = /^(https?|file):/.test(tab?.url || '') ? tab.title || '' : '';
  chrome.runtime.onMessage.addListener((m) => { if (m.to === 'popup' && m.type === 'state') render(m.state); });
  render(await send({ type: 'get-state' }));
  setInterval(() => send({ type: 'check-server' }).catch(() => {}), 3000);

  window.addEventListener('hashchange', () => {
    render(state);
    window.scrollTo(0, 0);
    $(route() === 'home' ? '#open-settings' : settingsHeading).focus({preventScroll: true});
  });
  $('#server').onclick = () => send({ type: 'check-server' });
  if (/^[a-p]{32}$/.test(chrome.runtime.id)) $('#host-install').textContent = `sh native/install.sh ${chrome.runtime.id}`;
  if (VoiceOnUI.storeVideo) {
    const install = 'sh install.sh --product voiceon --extension-id ' + chrome.runtime.id;
    $('#host-install').textContent = install;
    $('#setup code').textContent = install;
    const guide = document.createElement('a');
    guide.href = 'https://github.com/TheWhiteWater/VoiceOn#chrome-web-store';
    guide.target = '_blank';
    guide.rel = 'noopener noreferrer';
    guide.textContent = 'VoiceOn · Linux · GitHub';
    $('#setup').append(guide);
  }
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
  $('#ui-language').onchange = (e) => send({ type: 'set-ui-language', language: e.target.value }).then(render);
  popupOptions.connectControls?.();
}
