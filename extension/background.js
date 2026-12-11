// VoiceOn MV3 service worker. Register all Chrome listeners synchronously, even on a cold wake.
importScripts('lang.js', 'sync.js', 'captions.js', 'dubmenu.js',
  'background/session.js', 'background/platform.js', 'background/youtube.js', 'background/reading.js', 'background/dubbing.js');

const { prefs, service } = workerSession;
const platform = createWorkerPlatform(service, publish, () => videoDubbing.video);
const pageReader = createPageReader({ prefs, service, publish, platform });
const videoDubbing = createVideoDubbing({ prefs, service, publish, platform }, createYouTubePage(platform));
const restored = workerSession.restore().then(({ reading, dub }) => {
  pageReader.restore(reading);
  videoDubbing.restore(dub);
  videoDubbing.resumePolling();
});

function view() {
  return { ...pageReader.view(), ...prefs, ...service, dub: videoDubbing.summary() };
}

function publish(save = true) {
  if (save) workerSession.save(pageReader.snapshot(), videoDubbing.snapshot());
  chrome.runtime.sendMessage({ to: 'popup', type: 'state', state: view() }).catch(() => {});
}

async function dispatch(msg, sender) {
  await restored;
  if (msg.type?.startsWith('dub-') || ['seam', 'hold-done', 'track-error'].includes(msg.type)) {
    const result = await videoDubbing.handle(msg, sender);
    return result === undefined ? view() : result;
  }
  const tab = sender.tab?.id;
  switch (msg.type) {
    case 'get-state':
      if (msg.tabCheck) return videoDubbing.panel(tab, msg.pageVideo ?? msg.video, sender.documentId);
      platform.checkServer().then(() => publish(false));
      return view();
    case 'open-settings': return platform.openSettings(sender.tab);
    case 'check-server': {
      const status = await platform.checkServer();
      platform.badge(status === 'down'); publish(false);
      return status;
    }
    case 'start-server': return platform.startServer();
    case 'get-config': case 'set-config': return platform.config(msg);
    case 'log': platform.report(msg.area || 'page', msg.message); return view();
    default:
      await pageReader.handle(msg, tab);
      return view();
  }
}

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (msg.to === 'player' || msg.to === 'popup') return false;
  dispatch(msg, sender).then(reply);
  return true;
});

self.addEventListener?.('unhandledrejection', (e) => platform.report('extension', e.reason?.stack || e.reason));
self.addEventListener?.('error', (e) => platform.report('extension', e.error?.stack || e.message));

chrome.commands.onCommand.addListener(async (cmd, tab) => {
  await restored;
  if (!tab) return;
  if (cmd === 'toggle') await pageReader.toggle(tab.id);
  if (cmd === 'read-selection') await pageReader.readSelection(tab.id);
});

chrome.runtime.onInstalled.addListener(() => {
  // the scripts left in open YouTube pages by the version before are cut off from the extension (they let go of the
  // video and take their button away, dub.js and yt.js): this version puts its own in, without a page reload
  chrome.tabs.query({ url: 'https://www.youtube.com/*' }).then((tabs) => {
    for (const t of tabs) {
      chrome.scripting.executeScript({ target: { tabId: t.id }, files: ['sync.js', 'dub.js', 'dubmenu.js', 'yt.js'] }).catch(() => {});
    }
  }).catch(() => {});
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({ id: 'read-selection', title: 'Озвучить выделенное', contexts: ['selection'] });
    chrome.contextMenus.create({ id: 'read-page', title: 'Читать страницу вслух', contexts: ['page'] });
  });
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  await restored;
  if (!tab) return;
  if (info.menuItemId === 'read-selection') await pageReader.readSelection(tab.id, info.frameId, info.selectionText);
  if (info.menuItemId === 'read-page') await pageReader.start(tab.id);
});

chrome.tabs.onUpdated?.addListener(async (tabId, change) => {
  if (!change.url) return;
  await restored;
  await videoDubbing.tabUpdated(tabId, change.url);
});

chrome.tabs.onRemoved.addListener(async (tabId) => {
  await restored;
  pageReader.tabRemoved(tabId);
  await videoDubbing.tabRemoved(tabId);
});
