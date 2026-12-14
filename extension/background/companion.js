// Register listeners before the MV3 worker goes idle. Each product supplies its own state and commands.
function registerCompanion({ titleKey, platform, restore, view, publish, handle, languageChanged, panel }) {
  const setTitle = () => chrome.action.setTitle({ title: VoiceOnUI.t(titleKey) });
  const ready = workerSession.restore().then(snapshot => { setTitle(); restore(snapshot); });
  async function dispatch(msg, sender) {
    await ready;
    switch (msg.type) {
      case 'get-state':
        if (panel && msg.tabCheck) return panel(sender.tab?.id, msg.pageVideo ?? msg.video, sender.documentId);
        platform.checkServer().then(() => publish(false));
        return view();
      case 'set-ui-language':
        if (VoiceOnUI.supportsLocale(msg.language) && (msg.language !== 'uk' || typeof VoiceOnMenu !== 'undefined')) {
          const language = VoiceOnUI.setLanguage(msg.language);
          workerSession.prefs.uiLanguage = language;
          await chrome.storage.local.set({ uiLanguage: language });
          setTitle(); languageChanged(); publish();
        }
        return view();
      case 'check-server': {
        const status = await platform.checkServer();
        platform.badge(status === 'down'); publish(false);
        return status;
      }
      case 'start-server': return platform.startServer();
      case 'log': platform.report(msg.area || 'extension', msg.message); return view();
      default: {
        const result = await handle(msg, sender);
        return result === undefined ? view() : result;
      }
    }
  }
  chrome.runtime.onMessage.addListener((msg, sender, reply) => {
    if (msg.to === 'player' || msg.to === 'popup') return false;
    dispatch(msg, sender).then(reply);
    return true;
  });
  self.addEventListener?.('unhandledrejection', e => platform.report('extension', e.reason?.stack || e.reason));
  self.addEventListener?.('error', e => platform.report('extension', e.error?.stack || e.message));
  chrome.runtime.onStartup.addListener(() => ready);
  return ready;
}
