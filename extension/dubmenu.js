// What the panel at the VoiceOn button in the YouTube player offers (docs/spec/video-dub.md, version 4).
// Pure: no page, no chrome API; yt.js draws it, tests/dubmenu.test.mjs checks it.
var VoiceOnMenu = (() => {
  const LANGS = [{ value: 'ru', label: 'Русский' }, { value: 'en', label: 'English' }, { value: 'zh', label: '中文' }];
  const OMNI = 'omnivoice:';
  const VOICES = {
    'female, middle-aged': 'Женский, средних лет', 'female, young adult': 'Женский, молодой',
    'female, elderly': 'Женский, пожилой', 'male, middle-aged': 'Мужской, средних лет',
    'male, low pitch': 'Мужской, низкий', 'male, young adult': 'Мужской, молодой', 'male, elderly': 'Мужской, пожилой',
  };
  const PRESETS = Object.keys(VOICES).map((v) => OMNI + v);   // when the server has not said which it has

  const voiceName = (id) => { const v = String(id || '').replace(OMNI, ''); return VOICES[v] || v; };

  // tracks: [{code, name, auto}] from the player. One entry per language, the person-made captions over YouTube's
  // automatic ones; the server is asked for a language, not for a particular track.
  function sourceOptions(tracks = []) {
    const by = new Map();
    for (const t of tracks) {
      if (!t?.code) continue;
      const had = by.get(t.code);
      if (!had || (had.auto && !t.auto)) by.set(t.code, t);
    }
    const label = (t) => (t.auto && !/auto/i.test(t.name) ? `${t.name}, автосубтитры` : t.name || t.code);
    return [{ value: '', label: 'Авто', hint: 'субтитры, а если их нет — распознавание речи' },
      ...[...by.values()].map((t) => ({ value: t.code, label: label(t) })),
      { value: 'whisper', label: 'Распознать речь', hint: 'Whisper, даже если субтитры есть' }];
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

  return { LANGS, PRESETS, voiceName, sourceOptions, sourceLabel, captionsText, words };
})();
