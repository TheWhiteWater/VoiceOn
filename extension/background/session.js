// Each installed product owns its own Chrome storage. Read older flat 0.31 sessions on upgrade.
const workerSession = (() => {
  const isReader = chrome.runtime.getManifest().name === 'Page Reader';
  const defaults = isReader
    ? { lang: 'auto', lastLang: 'en', rates: { ru: 1, en: 1 }, voices: {}, volume: 1 }
    : { dubLang: VoiceOnMenu.defaultTarget, dubVoices: {}, dubVolume: 1, duck: 0.2, dubSource: { video: '', source: '' }, subs: true };
  const prefs = { uiLanguage: 'en', ...defaults };
  const service = { server: 'unknown' };
  const serviceKeys = ['server', 'serverLangs', 'serverVoices', 'defaultVoices', 'starting'];

  async function restore() {
    const { state = {}, dub } = await chrome.storage.session.get(['state', 'dub']);
    const saved = await chrome.storage.local.get([...Object.keys(prefs), 'rate', 'volume', 'voices', 'lang']);
    const reading = isReader ? { ...state } : {};
    for (const key of serviceKeys) {
      if (key in state) service[key] = state[key];
      delete reading[key];
    }
    for (const key of Object.keys(prefs)) {
      if (key in state) prefs[key] = state[key];
      if (key in saved) prefs[key] = saved[key];
      delete reading[key];
    }
    prefs.uiLanguage = VoiceOnUI.setLanguage(saved.uiLanguage);
    if (isReader) {
      const oldRate = saved.rate ?? 1;
      prefs.rates = { ru: oldRate, en: oldRate, ...(saved.rates || state.rates || {}) };
      // Ignore the old combined extension's video-only session fields.
      for (const key of ['dubLang', 'dubVoices', 'dubSource', 'dubVolume', 'duck', 'subs']) delete reading[key];
    } else {
      prefs.dubVoices = saved.dubVoices ?? state.dubVoices ?? Object.fromEntries(
        Object.entries(saved.voices || {}).filter(([, v]) => String(v).startsWith('omnivoice:')));
      // Before 0.37 Ukrainian had no engine choice. Keep the timbre on upgrade.
      const uk = prefs.dubVoices.uk;
      if (VoiceOnMenu.PRESETS.includes(uk) && !(await chrome.storage.local.get('ukEngineChosen')).ukEngineChosen) {
        prefs.dubVoices = { ...prefs.dubVoices, uk: uk.replace('omnivoice:', 'qwen-uk:') };
        await chrome.storage.local.set({ dubVoices: prefs.dubVoices, ukEngineChosen: true });
      }
      prefs.dubVolume = saved.dubVolume ?? state.dubVolume ?? saved.volume ?? 1;
      const target = saved.dubLang ?? state.dubLang ?? saved.lang;
      prefs.dubLang = VoiceOnMenu.supportsTarget(target) ? target : VoiceOnMenu.defaultTarget;
    }
    return { reading, dub };
  }

  function save(reading, dub) {
    const state = { ...reading, ...prefs, ...service };
    chrome.storage.session.set(isReader ? { state } : { state, dub });
  }
  return { prefs, service, restore, save };
})();
