// VoiceOn: split text into runs of one script at sentence ends, so a block holding an English original and
// its Russian translation (page translators often put both in one <p>) is read by two voices, each at its own
// speed. Used by content.js (page reading) and background.js (selected text).
(function (g) {
  const LAT = /[A-Za-z]/g;
  const CYR = /[А-Яа-яЁё]/g;
  const count = (s, re) => (s.match(re) || []).length;
  const scriptOf = (s) => {
    const lat = count(s, LAT), cyr = count(s, CYR);
    return lat + cyr === 0 ? null : (lat > cyr ? 'en' : 'ru');
  };

  // Russian with a few English names (or the other way round) stays whole: both scripts must have `min` letters.
  g.splitByScript = function splitByScript(text, min = 40) {
    if (count(text, LAT) < min || count(text, CYR) < min) return [text];
    const runs = [];
    // a sentence end, or a full stop glued to a capital of the other script ("skills.Как": a translation
    // appended without a space)
    const parts = text.split(/(?<=[.!?…])\s+|(?<=[A-Za-z0-9)][.!?…])(?=[А-ЯЁ])|(?<=[А-Яа-яЁё0-9)][.!?…])(?=[A-Z])/);
    for (const sentence of parts) {
      const lang = scriptOf(sentence);
      const last = runs[runs.length - 1];
      if (last && (lang === null || lang === last.lang)) last.text += ' ' + sentence;
      else if (!last && lang === null) runs.push({ lang: null, text: sentence });
      else if (last && last.lang === null) { last.lang = lang; last.text += ' ' + sentence; }
      else runs.push({ lang, text: sentence });
    }
    return runs.map((r) => r.text.trim()).filter(Boolean);
  };
})(globalThis);
