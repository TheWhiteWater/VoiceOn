// Playback controls and reading preferences for the current page.
const serviceDescription = 'readService', settingsHeading = '#reading-settings';
const route = () => location.hash === '#preferences' ? 'reading' : 'home';
let voiceKey = '';
const NAMES = { xenia: 'Xenia', baya: 'Baya', kseniya: 'Kseniya', aidar: 'Aidar', eugene: 'Eugene' };
function voiceOptions(list) {
  const omni = list.filter((v) => v.startsWith('omnivoice:')), other = list.filter((v) => !v.startsWith('omnivoice:'));
  const group = (label, items, name) => {
    const g = document.createElement('optgroup'); g.label = label;
    items.forEach((v) => g.appendChild(new Option(name(v), v))); return g;
  };
  return [omni.length && group('OmniVoice', omni, VoiceOnUI.voiceName),
    other.length && group('Silero', other, (v) => NAMES[v] || (/^en_\d+$/.test(v) ? t('voiceNumber', { number: Number(v.slice(3)) + 1 }) : v))].filter(Boolean);
}

const rateText = (rate) => `${Number((+rate).toFixed(2)).toLocaleString(VoiceOnUI.language)}×`;
function setSlider(id, value, format) {
  const input = $(`#${id}`);
  input.value = value;
  $(`#${id}-v`).textContent = format(value);
}

function renderVoices(s) {
  const list = s.serverVoices || {};
  const key = JSON.stringify([VoiceOnUI.language, list]);
  for (const lang of ['ru', 'en']) {
    const options = list[lang] || [];
    const select = $(`#voice-${lang}`);
    if (key !== voiceKey) select.replaceChildren(...voiceOptions(options));
    if (options.length) {
      const preferred = s.voices?.[lang];
      select.value = options.includes(preferred) ? preferred : (s.defaultVoices?.[lang] || options[0]);
    }
    $(`#defaults-${lang}`).hidden = !options.length;
    setSlider(`rate-${lang}`, s.rates?.[lang] ?? 1, rateText);
  }
  voiceKey = key;
  $('#reading-language').value = s.lang || 'auto';
  $('#reading-language option[value="en"]').disabled = !list.en?.length;
}

function renderProduct(s, ready, home) {
  const active = ['playing', 'paused', 'loading'].includes(s.status);
  const ownsReading = s.tabId === tabId && (!s.pageUrl || !tabUrl || s.pageUrl === tabUrl);
  const reading = active || (s.count > 0 && ownsReading);

  document.body.toggleAttribute('data-reading', active && home);
  $('#reader').hidden = !home || (!ready && !active);
  $('#reading-prefs').hidden = home || !ready;
  $('#title').textContent = reading ? (s.title || t('pageReader')) : (tabTitle || t('pageReader'));
  const snippet = reading ? s.result || s.current || (s.status === 'loading' ? t('preparingText') : '') : '';
  $('#snippet').textContent = snippet;
  $('#snippet').hidden = !snippet;
  $('#read-selection').hidden = !ready;
  $('#progress').hidden = !reading || !s.count;
  const frac = s.count ? (s.index + (s.d ? Math.min(1, s.t / s.d) : 0)) / s.count : 0;
  $('#fill').style.width = `${(s.status === 'done' ? 1 : frac) * 100}%`;
  $('#counter').textContent = t('paragraphOf', { current: s.index + 1, total: s.count });
  $('#clock').textContent = s.d ? `${fmt(s.t)} / ${fmt(s.d)}` : '';
  const playing = s.status === 'playing' || s.status === 'loading';
  $('#play-glyph').setAttribute('href', playing ? '#i-pause' : '#i-play');
  $('#play-label').textContent = playing ? t('pause') : (s.status === 'paused' ? t('resume') : t('readPage'));
  // The offscreen player may already have audio when the local service goes away.
  const cachedPlayback = playing || (s.status === 'paused' && s.playId && !s.stalled);
  $('#play').disabled = (!ready && !cachedPlayback);
  $('#prev').hidden = $('#next').hidden = !reading || !s.count;
  $('#prev').disabled = !ready || !s.count || s.index === 0;
  $('#next').disabled = !ready || !s.count || s.index >= s.count - 1;

  // A speed change on the reader applies to the language currently heard.
  const lang = VoiceOnUI.languageName(s.rateLang);
  $('#rate-language').textContent = (s.serverLangs || []).length > 1 && lang ? lang : '';
  $('#rate').title = lang ? t('speedFor', { language: lang }) : t('readingSpeed');
  $('#rate').setAttribute('aria-label', $('#rate').title);
  setSlider('rate', s.rate, rateText);
  setSlider('volume', s.volume, (v) => `${Math.round(v * 100)}%`);

  if (!home && ready) renderVoices(s);
  $('#error').hidden = !s.error;
  $('#error').textContent = s.error || '';
  $('#here').hidden = !ready || !(active && tabId && !ownsReading);
}
function connectControls() {
  $('#play').onclick = () => send({ type: 'toggle', tabId }).then(render);
  $('#read-selection').onclick = () => send({ type: 'read-selection', tabId }).then(render);
  $('#prev').onclick = () => send({ type: 'prev' }).then(render);
  $('#next').onclick = () => send({ type: 'next' }).then(render);
  $('#here').onclick = () => send({ type: 'start', tabId }).then(render);
  for (const lang of ['ru', 'en']) {
    $(`#voice-${lang}`).onchange = (e) => send({ type: 'set-voice', lang, voice: e.target.value }).then(render);
    $(`#rate-${lang}`).oninput = (e) => {
      setSlider(`rate-${lang}`, e.target.value, rateText);
      send({ type: 'set-rate', lang, rate: +e.target.value });
    };
  }
  $('#reading-language').onchange = (e) => send({ type: 'set-lang', lang: e.target.value }).then(render);
  $('#rate').oninput = (e) => { setSlider('rate', e.target.value, rateText); send({ type: 'set-rate', rate: +e.target.value }); };
  $('#volume').oninput = (e) => { $('#volume-v').textContent = `${Math.round(e.target.value * 100)}%`; send({ type: 'set-volume', volume: +e.target.value }); };
  document.addEventListener('keydown', (e) => {
    if (route() !== 'home' || $('#reader').hidden || $('#transport').hidden || e.defaultPrevented ||
        e.target.closest('button, input, select, textarea, a, summary, [contenteditable]')) return;
    if (e.code === 'Space') { e.preventDefault(); $('#play').click(); }
    if (e.key === 'ArrowLeft' && !$('#prev').hidden) $('#prev').click();
    if (e.key === 'ArrowRight' && !$('#next').hidden) $('#next').click();
  });
}
connectPopup({ connectControls });
