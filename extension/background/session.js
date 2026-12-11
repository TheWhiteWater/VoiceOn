// Restore and save the existing storage format for the reader, the dub and user preferences.
const workerSession = (() => {
  const prefs = {
    uiLanguage: 'en', lang: 'auto', lastLang: 'ru', rates: { ru: 1, en: 1 }, voices: {}, volume: 1,
    dubLang: 'ru', dubVoices: {}, dubVolume: 1, duck: 0.2, dubSource: { video: '', source: '' }, subs: true,
  };
  const service = { server: 'unknown' };
  const serviceKeys = ['server', 'serverLangs', 'serverVoices', 'defaultVoices', 'starting'];

  async function restore() {
    const { state, dub } = await chrome.storage.session.get(['state', 'dub']);
    const saved = await chrome.storage.local.get(['uiLanguage', 'rate', 'rates', 'volume', 'lang', 'lastLang', 'voices', 'dubLang', 'duck', 'subs',
      'dubVoices', 'dubVolume']);
    // The stored reader and the popup use a flat object. Keep these public keys across upgrades.
    const reading = { ...(state || {}) };
    for (const key of Object.keys(reading)) {
      if (Object.hasOwn(prefs, key)) prefs[key] = reading[key];
      else if (serviceKeys.includes(key)) service[key] = reading[key];
      else continue;
      delete reading[key];
    }
    const oldRate = saved.rate ?? 1;  // 0.2.x stored one rate for both languages
    const voices = saved.voices ?? {};
    Object.assign(prefs, {
      uiLanguage: VoiceOnUI.setLanguage(saved.uiLanguage),
      rates: { ru: oldRate, en: oldRate, ...(saved.rates || {}) },
      volume: saved.volume ?? 1, lang: saved.lang ?? 'auto', lastLang: saved.lastLang ?? 'ru', voices,
      // Versions before 0.16 stored video voices with the page-reading voices.
      dubVoices: saved.dubVoices ?? Object.fromEntries(Object.entries(voices).filter(([, v]) => String(v).startsWith('omnivoice:'))),
      dubVolume: saved.dubVolume ?? saved.volume ?? 1, dubLang: saved.dubLang ?? (saved.lang === 'en' ? 'en' : 'ru'),
      duck: saved.duck ?? 0.2, subs: saved.subs ?? true,
    });
    return { reading, dub };
  }

  function save(reading, dub) {
    chrome.storage.session.set({ state: { ...reading, ...prefs, ...service }, dub });
  }
  return { prefs, service, restore, save };
})();
