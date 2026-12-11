// What the panel at the VoiceOn button in the YouTube player offers (docs/spec/video-dub.md, version 4).
// Pure: no page, no chrome API; yt.js draws it, tests/dubmenu.test.mjs checks it.
var VoiceOnMenu = (() => {
  const { t, languageName } = VoiceOnUI;
  const OMNI = 'omnivoice:';
  const VOICES = {
    'female, middle-aged': 'femaleMiddle', 'female, young adult': 'femaleYoung',
    'female, elderly': 'femaleElderly', 'male, middle-aged': 'maleMiddle',
    'male, low pitch': 'maleLow', 'male, young adult': 'maleYoung', 'male, elderly': 'maleElderly',
  };
  const PRESETS = Object.keys(VOICES).map((v) => OMNI + v);   // when the server has not said which it has

  const voiceName = (id) => { const v = String(id || '').replace(OMNI, ''); return VOICES[v] ? t(VOICES[v]) : v; };

  function trackName(code, fallback, auto) {
    const name = languageName(code, fallback);
    return auto ? t('autoCaptions', { name }) : name;
  }

  // tracks: [{code, name, auto}] from the player. One entry per language, the person-made captions over YouTube's
  // automatic ones; the server is asked for a language, not for a particular track.
  function sourceOptions(tracks = []) {
    const by = new Map();
    for (const t of tracks) {
      if (!t?.code) continue;
      const had = by.get(t.code);
      if (!had || (had.auto && !t.auto)) by.set(t.code, t);
    }
    return [{ value: '', label: t('autoSource'), hint: t('autoHint') },
      ...[...by.values()].map((t) => ({ value: t.code, label: trackName(t.code, t.name, t.auto) })),
      { value: 'whisper', label: t('recognize'), hint: t('whisperHint') }];
  }
  const sourceLabel = (value, tracks) => sourceOptions(tracks).find((o) => o.value === (value || ''))?.label || value;

  // 0.29: the captions as text to copy: lines joined by a space, a new line where the captions pause for 2 s or more
  // (by their own times; automatic lines overlap and are never a pause)
  const PAUSE = 2;
  function captionsText(segments = []) {
    let out = '', end = null;
    for (const s of segments) {
      const t = String(s?.text || '').replace(/\s+/g, ' ').trim();
      if (!t) continue;
      if (out) out += end != null && s.start - end >= PAUSE ? '\n' : ' ';
      out += t;
      end = Math.max(end ?? 0, s.start + (s.duration || 0));
    }
    return out;
  }
  const words = (text) => (String(text).match(/\S+/g) || []).length;

  return { get LANGS() { return ['ru', 'en', 'zh'].map((value) => ({ value, label: languageName(value) })); },
    PRESETS, voiceName, trackName, sourceOptions, sourceLabel, captionsText, words };
})();
