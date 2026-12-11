// The active article or selection and the lifecycle of its queued paragraphs.
function createPageReader({ prefs, service, publish, platform }) {
  const { SERVER, callIn, toPlayer, ensureOffscreen, checkServer, badge, report } = platform;

  const { t, msg, format } = VoiceOnUI;
  const PREFETCH = 2;              // paragraphs fetched ahead of the one playing

  const idle = () => ({
    status: 'idle',               // idle | loading | playing | paused | done | partial | error
    mode: 'page',                 // page (Readability article) | selection (selected text)
    hint: '',                     // the page's <html lang>, for paragraphs without letters
    tabId: null, pageUrl: '', session: '', title: '', paragraphs: [], ids: [], langs: [],
    index: 0, offset: 0, t: 0, d: 0, error: '',
    completed: [], failed: {}, result: '',
  });
  let reading = idle();

  // The language whose speed applies now: the forced one, else the paragraph playing, else the last one heard.
  const langOf = (i) => (prefs.lang === 'ru' || prefs.lang === 'en') ? prefs.lang : (reading.langs[i] || prefs.lastLang || 'ru');
  const rateLang = () => (reading.ids.length && reading.status !== 'idle') ? langOf(reading.index) : langOf(-1);
  const rateFor = (lang) => prefs.rates[lang] ?? 1;

  async function pageCall(tabId, name, ...args) { return callIn({ tabId }, '__voiceOn', name, args); }
  const toTab = ({ type, index }) => pageCall(reading.tabId, type, ...(index != null ? [index] : []));

  async function extract(tabId) {
    let r = await pageCall(tabId, 'extract');
    if (r) return r.value;
    await chrome.scripting.insertCSS({ target: { tabId }, files: ['content.css'] });
    await chrome.scripting.executeScript({ target: { tabId }, files: ['vendor/Readability.js', 'content.js'] });
    r = await pageCall(tabId, 'extract');
    if (!r) throw Object.assign(new Error('Page script unavailable'), { reason: msg('scriptUnavailable') });
    return r.value;
  }

  const restoreReason = (reason) => VoiceOnUI.fromPrevious(reason, ['audioHttp', 'audioFailed', 'scriptUnavailable']);
  function restore(saved) {
    // A pre-0.16 reader session could point to a video.
    if (saved.mode === 'video') delete service.starting;
    reading = saved.mode === 'video' ? idle() : { ...idle(), ...saved };
    reading.result = VoiceOnUI.fromPrevious(reading.result, ['finished', 'endOfText', 'skipped', 'noSpeech']);
    reading.error = VoiceOnUI.fromPrevious(reading.error, ['selectFirst', 'noPageText', 'retryReading', 'cannotReadPage',
      'textRejectedStatus', 'textRejected', 'missingEnglish', 'missingChinese']);
    if (reading.error?.args?.reason) reading.error.args.reason = restoreReason(reading.error.args.reason);
    for (const index of Object.keys(reading.failed)) reading.failed[index] = restoreReason(reading.failed[index]);
  }

  function view() {
    return { ...reading, title: reading.mode === 'selection' && reading.title ? t('selectedText') : reading.title,
      error: format(reading.error), result: format(reading.result), paragraphs: undefined, ids: undefined, langs: undefined, completed: undefined, failed: undefined,
      count: reading.ids.length, current: reading.paragraphs[reading.index] || '', currentLang: reading.langs[reading.index] || '',
      rateLang: rateLang(), rate: rateFor(rateLang()) };
  }

  let readRequest = 0, prefetchSequence = 0, playRequest = 0;
  let selectionRequest = 0;
  let pendingPrefetch = null;
  // Clean state for a new reading; false when the server is down (the popup then shows how to start it).
  async function begin(tabId, mode, request) {
    if (request !== readRequest) return false;
    stop(false);
    reading = { ...idle(), tabId, mode, status: 'loading' };
    publish();
    const down = await checkServer() === 'down';
    if (request !== readRequest) return false;
    badge(down);
    if (down) { reading.status = 'idle'; publish(); return false; }
    return true;
  }

  // A YouTube video page: reading the page is not offered there, the video has its own button (version 7).
  async function isVideoPage(tabId) {
    try {
      const [r] = await chrome.scripting.executeScript({ target: { tabId },
        func: () => /(^|\.)youtube\.com$/.test(location.hostname) && !!document.querySelector('video')
          && !!(new URLSearchParams(location.search).get('v') || /\/(shorts|embed)\//.test(location.pathname)) });
      return !!r?.result;
    } catch { return false; }
  }

  async function start(tabId) {
    const request = ++readRequest;
    if (await isVideoPage(tabId)) return;
    if (!await begin(tabId, 'page', request)) return;
    let res;
    try { res = await extract(tabId); }
    catch (e) { if (request === readRequest) fail(msg('cannotReadPage', { reason: e.reason || e.message || String(e) })); return; }
    if (request !== readRequest) return;
    if (!res || !res.paragraphs.length) return fail(msg('noPageText'));
    reading.pageUrl = res.url || '';
    // a block holding an English original and its Russian translation is read as two paragraphs, one voice
    // each; blockOf[i] is the page block paragraph i came from (highlight and alt+click go by block).
    // Done here, not in content.js: a content script left in the tab by an earlier load of the extension
    // threw "splitByScript is not defined" when it relied on lang.js being injected next to it.
    const parts = [], blockOf = [];
    res.paragraphs.forEach((t, b) => splitByScript(t).forEach((p) => { parts.push(p); blockOf.push(b); }));
    reading.blockOf = blockOf;
    await speak(res.title, parts, res.lang);
  }

  // Selected text: line breaks of the selection become paragraphs. The page is not highlighted (the selection is).
  async function readSelection(tabId, frameId, fallback = '') {
    const requestAtSelection = readRequest, selection = ++selectionRequest;
    let text = '', hint = '', foundUrl = '';
    try {
      const target = frameId != null ? { tabId, frameIds: [frameId] } : { tabId, allFrames: true };
      const found = await chrome.scripting.executeScript({ target,
        func: () => ({ text: getSelection().toString(), lang: document.documentElement.lang || '',
          url: location.href?.split('#')[0] || '' }) });
      foundUrl = found.find((r) => r.frameId === 0)?.result?.url || '';
      const hit = found.map((r) => r.result).find((r) => r && r.text.trim());
      if (hit) ({ text, lang: hint } = hit);
    } catch {}
    text ||= fallback;                                   // pages where scripts are not allowed: the menu's flat copy
    const paragraphs = text.split(/\n+/).map((p) => p.replace(/\s+/g, ' ').trim()).filter((p) => /[\p{L}\p{N}]/u.test(p))
      .flatMap((p) => splitByScript(p));
    if (requestAtSelection !== readRequest || selection !== selectionRequest) return;
    if (!paragraphs.length) {
      reading.error = msg('selectFirst');
      publish();
      return;
    }
    if (!await begin(tabId, 'selection', ++readRequest)) return;
    reading.pageUrl = foundUrl;
    await speak('Selected text', paragraphs, hint);
  }

  // Queue the paragraphs on the server (it picks the language of each) and play from `from`.
  async function speak(title, paragraphs, hint = '', from = 0, play = true, offset = 0) {
    const state = reading, sequence = ++prefetchSequence;
    const pending = {sequence, play};
    pendingPrefetch = pending;
    reading.title = title; reading.paragraphs = paragraphs; reading.hint = hint; reading.session = `${reading.tabId}-${Date.now()}-${sequence}`;
    try {
      const r = await fetch(`${SERVER}/prefetch`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ paragraphs: reading.paragraphs, session: reading.session, lang: prefs.lang, hint, voices: prefs.voices }),
      });
      if (!r.ok) {
        const error = await r.json().catch(() => null);
        if (reading === state && pendingPrefetch === pending) {
          const known = ['missingEnglish', 'missingChinese'];
          const detail = known.includes(error?.code) ? msg(error.code) : VoiceOnUI.fromPrevious(error?.detail, known);
          fail(detail || msg('textRejectedStatus', { status: r.status }),
            `Could not prepare reading (HTTP ${r.status}).`);
        }
        return;
      }
      const res = await r.json();
      if (reading !== state || pendingPrefetch !== pending) return;
      reading.ids = res.ids; reading.langs = res.langs || [];
    } catch (e) {
      if (reading === state && pendingPrefetch === pending) {
        service.server = 'down';
        fail(msg('textRejected', { reason: e.message }), 'No response to the reading request.');
      }
      return;
    } finally { if (pendingPrefetch === pending) pendingPrefetch = null; }
    if (play && reading.status !== 'paused') await playIndex(from, offset); else publish();
  }

  // The language was switched mid-reading: queue again and restart the current paragraph in the new voice.
  async function relang() {
    if (!readingActive()) return publish();
    const offset = reading.status === 'paused' ? reading.offset : 0;
    ++playRequest;
    reading.playId = null;
    reading.stalled = true;
    toPlayer({ type: 'stop' }).catch(() => {});
    await speak(reading.title, reading.paragraphs, reading.hint, reading.index, true, offset);
  }

  const readingActive = () => reading.paragraphs.length && ['loading', 'playing', 'paused'].includes(reading.status);

  function fail(message, diagnostic = 'Could not start reading.') {
    report('reading', diagnostic);
    reading.status = 'error'; reading.error = message; publish();
  }

  async function playIndex(i, offset = 0) {
    const request = ++playRequest;
    reading.stalled = false;
    if (i < 0 || i >= reading.ids.length) return finish();
    reading.index = i; reading.offset = offset; reading.t = 0; reading.d = 0; reading.status = 'loading'; reading.error = ''; reading.result = '';
    reading.playId = `${reading.session}:${i}:${Date.now()}:${request}`;
    publish();
    if (reading.mode === 'page') toTab({ type: 'highlight', index: reading.blockOf?.[i] ?? i }).catch(() => {});
    await ensureOffscreen();
    if (request !== playRequest || reading.status !== 'loading') return;
    const urls = reading.ids.slice(i, i + 1 + PREFETCH).map((id) => `${SERVER}/audio/${id}`);
    const lang = langOf(i);
    if (lang !== prefs.lastLang) { prefs.lastLang = lang; chrome.storage.local.set({ lastLang: lang }); }
    await toPlayer({ type: 'play', playId: reading.playId, url: urls[0], prefetch: urls.slice(1), rate: rateFor(lang), volume: prefs.volume, seek: offset, index: i });
  }

  async function finish() {
    const skipped = Object.values(reading.failed);
    if (skipped.length && !reading.completed.length) {
      reading.status = 'error';
      reading.result = msg('noSpeech');
      reading.error = msg('retryReading', { reason: skipped.at(-1) });
    } else if (skipped.length) {
      reading.status = 'partial';
      reading.result = msg('skipped', { count: skipped.length, total: reading.ids.length });
    } else {
      reading.status = 'done';
      reading.result = reading.completed.length === reading.ids.length ? msg('finished') : msg('endOfText');
    }
    reading.playId = null; reading.offset = 0; publish();
    toTab({ type: 'clear' }).catch(() => {});
  }

  async function pause() {
    const request = ++playRequest;
    if (reading.status === 'loading') {                 // still fetching: cancel it, resume restarts the paragraph
      toPlayer({ type: 'stop' }).catch(() => {});
      reading.playId = null; reading.status = 'paused'; reading.stalled = true; return publish();
    }
    if (reading.status !== 'playing') return;
    let offset = 0;
    try { const r = await toPlayer({ type: 'pause' }); offset = r?.t || 0; } catch {}
    if (request !== playRequest) return;
    reading.offset = offset;
    reading.status = 'paused'; publish();
  }

  async function resume() {
    const request = ++playRequest;
    if (pendingPrefetch?.play || !reading.ids.length) {
      reading.status = 'loading'; reading.stalled = false; return publish();
    }
    if (!reading.stalled) {
      try {
        const r = await toPlayer({ type: 'resume' });
        if (request !== playRequest) return;
        if (r === true) { reading.status = 'playing'; return publish(); }
      } catch {}
    }
    if (request !== playRequest) return;
    reading.stalled = false;
    await playIndex(reading.index, reading.offset);   // nothing loaded, or the player was closed while paused
  }

  function stop(save = true) {
    if (save) ++readRequest;
    ++playRequest;
    pendingPrefetch = null;
    toPlayer({ type: 'stop' }).catch(() => {});
    if (reading.tabId) toTab({ type: 'clear' }).catch(() => {});
    reading = idle();
    delete service.starting;
    if (save) publish();
  }

  // The toggle shortcut and the popup's button: pause or go on with the reading; else read this page (not a YouTube video).
  async function toggle(tabId) {
    if (reading.status === 'playing' || reading.status === 'loading') return pause();
    if (reading.status === 'paused') return resume();
    return start(tabId);
  }

  async function handle(msg, tab) {
    if (msg.type?.startsWith('player-') && (!reading.playId || msg.playId !== reading.playId)) return;
    switch (msg.type) {
      case 'start': await start(msg.tabId); break;
      case 'read-selection': await readSelection(msg.tabId); break;
      case 'toggle': await toggle(msg.tabId); break;
      case 'stop': await stop(); break;
      case 'prev': case 'next':
        if (!reading.ids.length) break;
        await playIndex(msg.type === 'next' ? reading.index + 1 : Math.max(0, reading.index - 1)); break;
      case 'seek':
        if (reading.mode !== 'page' || (tab != null && tab !== reading.tabId)) break;
        if (reading.ids.length) {                       // the page sends a block index: start at its first paragraph
          const i = reading.blockOf?.length ? reading.blockOf.indexOf(msg.index) : msg.index;
          if (i >= 0 && i < reading.ids.length) await playIndex(i);
        }
        break;
      case 'set-rate': {
        const lang = msg.lang ?? rateLang();
        if (msg.lang != null && !['ru', 'en'].includes(lang)) break;
        if (!Number.isFinite(msg.rate) || msg.rate < 0.7 || msg.rate > 2) break;
        prefs.rates = { ...prefs.rates, [lang]: msg.rate }; chrome.storage.local.set({ rates: prefs.rates });
        if (lang === rateLang()) toPlayer({ type: 'set', rate: msg.rate }).catch(() => {});
        publish(); break;
      }
      case 'set-lang':
        prefs.lang = msg.lang; chrome.storage.local.set({ lang: prefs.lang });
        await relang(); break;
      case 'set-voice': {                         // {lang, voice}: heard at once if that language is playing
        prefs.voices = { ...prefs.voices, [msg.lang]: msg.voice }; chrome.storage.local.set({ voices: prefs.voices });
        const active = readingActive();
        if (active && langOf(reading.index) === msg.lang) await relang();
        else if (active) await speak(reading.title, reading.paragraphs, reading.hint, reading.index, false);   // later paragraphs only
        else publish();
        break;
      }
      case 'set-volume':
        prefs.volume = msg.volume; chrome.storage.local.set({ volume: prefs.volume });
        toPlayer({ type: 'set', volume: prefs.volume }).catch(() => {}); publish(); break;
      // from the player: the reading's paragraphs
      case 'player-playing':
        if (reading.status === 'paused') break;
        reading.status = 'playing'; service.server = 'ok';
        reading.fitInfo = msg.fit ? { index: reading.index, rate: msg.rate, duration: msg.duration, fit: msg.fit } : null;
        publish(); break;
      case 'player-progress': reading.t = msg.t; reading.d = msg.d; publish(false); break;
      case 'player-ended':
        if (reading.status === 'paused') break;
        if (!reading.completed.includes(reading.index)) reading.completed.push(reading.index);
        delete reading.failed[reading.index];
        await playIndex(reading.index + 1);
        break;
      case 'player-error': {
        // Synthesizer errors can quote the source paragraph. Only persist a diagnostic we control.
        const reason = Number.isInteger(msg.status) && msg.status > 0
          ? VoiceOnUI.msg('audioHttp', { status: msg.status }) : VoiceOnUI.msg('audioFailed');
        if (!reading.completed.includes(reading.index)) reading.failed[reading.index] = reason;
        report('reading', `Paragraph ${reading.index + 1}: ${format(reason)}.`);
        await playIndex(reading.index + 1);
        break;
      }
    }
  }

  return { restore, snapshot: () => reading, view, handle, start, toggle, readSelection,
    tabRemoved(tabId) { if (tabId === reading.tabId) stop(); } };
}
