// VoiceOn owns only the YouTube player and its voice-over settings.
importScripts('ui.js', 'sync.js', 'captions.js', 'dubmenu.js', 'background/session.js',
  'background/platform.js', 'background/companion.js', 'background/youtube.js', 'background/dubbing.js');

const { prefs, service } = workerSession;
const platform = createWorkerPlatform(service, publish, () => videoDubbing.video);
const videoDubbing = createVideoDubbing({ prefs, service, publish, platform }, createYouTubePage(platform));
function view() { return { ...prefs, ...service, dub: videoDubbing.summary() }; }
function publish(save = true) {
  if (save) workerSession.save({}, videoDubbing.snapshot());
  chrome.runtime.sendMessage({ to: 'popup', type: 'state', state: view() }).catch(() => {});
}
const restored = registerCompanion({
  titleKey: 'videoActionTitle', platform, view, publish,
  restore({ dub }) { videoDubbing.restore(dub); videoDubbing.resumePolling(); },
  panel: videoDubbing.panel, languageChanged: videoDubbing.updateLanguage,
  async handle(msg, sender) {
    if (msg.type === 'models') {
      if (sender.url?.split('#')[0] !== chrome.runtime.getURL('popup.html')) return {error:true};
      return modelAction(msg.id, msg.action);
    }
    if (msg.type === 'open-settings') return openSettings(sender.tab);
    if (msg.type === 'get-config' || msg.type === 'set-config') return translatorConfig(msg);
    if (msg.type?.startsWith('dub-') || ['seam', 'hold-done', 'track-error'].includes(msg.type))
      return videoDubbing.handle(msg, sender);
  },
});
chrome.runtime.onInstalled.addListener(async () => {
  await restored;
  const tabs = await chrome.tabs.query({ url: 'https://www.youtube.com/*' });
  for (const tab of tabs) {
    chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ['ui.js', 'sync.js', 'dub.js', 'dubmenu.js', 'yt.js'] }).catch(() => {});
  }
});
chrome.tabs.onUpdated?.addListener(async (id, change) => {
  if (change.url) { await restored; await videoDubbing.tabUpdated(id, change.url); }
});
chrome.tabs.onRemoved.addListener(async id => { await restored; await videoDubbing.tabRemoved(id); });

async function openSettings(tab) {
  const popup = 'popup.html#settings';
  try {
    await chrome.action.setPopup({ tabId: tab?.id, popup });
    await chrome.action.openPopup({ windowId: tab.windowId });
  } catch {
    await chrome.windows.create({ url: chrome.runtime.getURL(popup), type: 'popup', width: 380, height: 640 });
  } finally {
    // A later click on the toolbar in this tab still opens the VoiceOn home screen.
    await chrome.action.setPopup({ tabId: tab?.id, popup: 'popup.html' }).catch(() => {});
  }
  return true;
}

async function translatorConfig(msg) {
  const { type, to, ...body } = msg;
  const options = { signal: AbortSignal.timeout(10000) };
  if (type === 'set-config') Object.assign(options, { method: 'POST',
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  try {
    const r = await fetch(`${platform.SERVER}/config`, options);
    const data = await r.json();
    return r.ok ? data : { error: data.detail || String(r.status) };
  } catch {
    return { error: VoiceOnUI.t('localUnavailable'), reason: VoiceOnUI.msg('localUnavailable') };
  }
}

async function modelAction(id, action) {
  const options = {signal: AbortSignal.timeout(10000)};
  if (action) Object.assign(options, {method:'POST', headers:{'Content-Type':'application/json'},
    body:JSON.stringify({id, action})});
  try {
    const response = await fetch(platform.SERVER + '/models', options);
    return response.ok ? await response.json() : {error:true};
  } catch { return {error:true}; }
}
