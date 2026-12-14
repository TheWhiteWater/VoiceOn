// Chrome scripting, the offscreen player, the local API and error reporting.
function createWorkerPlatform(service, publish, currentVideo) {

  const SERVER = 'http://127.0.0.1:3610';

  // Calls a function of content.js in the tab directly (executeScript), never through tabs.sendMessage: a content
  // script left in the tab by an earlier version of the extension still listens for messages and answered first
  // with its old code ("splitByScript is not defined"). This reaches only the copy this version injected.
  const VERSION = chrome.runtime.getManifest().version;
  async function callIn(target, global, name, args) {
    const [r] = await chrome.scripting.executeScript({ target,
      func: (g, name, args, v) => (window[g]?.version === v ? { value: window[g][name](...args) } : null),
      args: [global, name, args, VERSION] });
    return r?.result;                              // null: this version's script is not in the tab
  }

  const toPlayer = (msg) => chrome.runtime.sendMessage({ to: 'player', ...msg });
  const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms));

  async function checkServer() {
    try {
      const r = await fetch(`${SERVER}/health`, { signal: AbortSignal.timeout(1500) });
      const h = await r.json();
      service.server = h.ready ? 'ok' : 'loading';
      service.serverLangs = h.langs || ['ru'];
      if (h.voices && Object.keys(h.voices).length) service.serverVoices =
        typeof VoiceOnMenu !== 'undefined' && h.dub_voices ? h.dub_voices : h.voices;
      if (h.default_voices) service.defaultVoices = h.default_voices;
    } catch { service.server = service.starting ? 'loading' : 'down'; }       // not listening yet while it starts
    return service.server;
  }

  let creating = null;
  async function ensureOffscreen() {
    const ctx = await chrome.runtime.getContexts({ contextTypes: ['OFFSCREEN_DOCUMENT'] });
    if (ctx.length) return;
    creating ||= chrome.offscreen.createDocument({
      url: 'offscreen.html', reasons: ['AUDIO_PLAYBACK'], justification: 'Plays speech from the local companion while the toolbar is closed',
    }).finally(() => { creating = null; });
    await creating;
  }

  // a red "!" on the toolbar button when the server is off (menu and hotkeys have no popup to show it)
  function badge(down) {
    chrome.action.setBadgeText({ text: down ? '!' : '' });
    if (down) chrome.action.setBadgeBackgroundColor({ color: '#b91c1c' });
  }

  // The popup's "Start server" button: native/voiceon_host.py launches server.py, then we wait for the models.
  const HOST = 'com.brainops.voiceon';
  async function startServer() {
    let r;
    try { r = await chrome.runtime.sendNativeMessage(HOST, { cmd: 'start' }); }
    catch (e) {                                   // "Specified native messaging host not found." and the like
      return { ok: false, missingHost: /not found|forbidden/i.test(e.message), message: e.message };
    }
    if (!r?.ok) {
      const reason = r?.code === 'installFirst' ? VoiceOnUI.msg('installFirst', { folder: r.folder })
        : VoiceOnUI.fromPrevious(r?.message, ['installFirst']) || VoiceOnUI.msg('helperSilent');
      return { ok: false, reason, message: VoiceOnUI.format(reason) };
    }
    service.starting = true; service.server = 'loading'; publish(false);
    for (let i = 0; i < 90 && await checkServer() !== 'ok'; i++) await sleep(1000);
    service.starting = false;
    if (service.server !== 'ok') service.server = 'down';
    badge(service.server === 'down'); publish(false);
    return service.server === 'ok' ? { ok: true } : { ok: false, reason: VoiceOnUI.msg('serverTimeout'), message: VoiceOnUI.t('serverTimeout') };
  }

  // The error log (docs/spec/video-dub.md, «Журнал ошибок»): every error goes to the server's logs/errors.log with its
  // area (dub, captions, subs, panel, player, extension, reading), and the last 30 are kept here (storage "errors").
  function report(area, message, extra = {}) {
    const e = { area, message: String(message || '').slice(0, 2000), video: area === 'reading' ? '' : currentVideo() || '',
      version: chrome.runtime.getManifest().version, at: new Date().toISOString(), ...extra };
    fetch(`${SERVER}/log`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(e) })
      .catch(() => {});
    chrome.storage.local.get('errors').then(({ errors = [] }) => chrome.storage.local.set({ errors: [...errors, e].slice(-30) }))
      .catch(() => {});
  }

  return { SERVER, callIn, toPlayer, sleep, checkServer, ensureOffscreen, badge, startServer, report };
}
