// Page Reader only accesses a page when the user invokes reading.
importScripts('ui.js', 'lang.js', 'background/session.js', 'background/platform.js',
  'background/companion.js', 'background/reading.js');

const { prefs, service } = workerSession;
const platform = createWorkerPlatform(service, publish, () => '');
const reader = createPageReader({ prefs, service, publish, platform });
function view() { return { ...reader.view(), ...prefs, ...service }; }
function publish(save = true) {
  if (save) workerSession.save(reader.snapshot());
  chrome.runtime.sendMessage({ to: 'popup', type: 'state', state: view() }).catch(() => {});
}
const menuItems = [
  { id: 'read-selection', label: 'contextSelection', contexts: ['selection'] },
  { id: 'read-page', label: 'contextPage', contexts: ['page'] },
];
const restored = registerCompanion({
  titleKey: 'readerActionTitle', platform, view, publish,
  restore({ reading }) { reader.restore(reading); },
  languageChanged() {
    for (const item of menuItems) chrome.contextMenus.update(item.id, { title: VoiceOnUI.t(item.label) });
  },
  handle: (msg, sender) => reader.handle(msg, sender.tab?.id),
});
chrome.commands.onCommand.addListener(async (command, tab) => {
  await restored;
  if (!tab) return;
  if (command === 'toggle') await reader.toggle(tab.id);
  if (command === 'read-selection') await reader.readSelection(tab.id);
});
chrome.runtime.onInstalled.addListener(async () => {
  await restored;
  chrome.contextMenus.removeAll(() => {
    for (const { id, label, contexts } of menuItems) chrome.contextMenus.create({ id, title: VoiceOnUI.t(label), contexts });
  });
});
chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  await restored;
  if (!tab) return;
  if (info.menuItemId === 'read-selection') await reader.readSelection(tab.id, info.frameId, info.selectionText);
  if (info.menuItemId === 'read-page') await reader.start(tab.id);
});
chrome.tabs.onRemoved.addListener(async id => { await restored; reader.tabRemoved(id); });
