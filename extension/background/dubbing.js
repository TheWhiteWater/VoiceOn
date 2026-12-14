// Manage the YouTube dub, its server job and the audio that belongs to the active video.
function createVideoDubbing({ prefs, service, publish, platform }, youtube) {
  const { msg, format, t } = VoiceOnUI;
  const { SERVER, toPlayer, sleep, ensureOffscreen, report } = platform;
  const { dubCall, captionsOf } = youtube;

  // The dub of a video. on: the person switched it on (only the switch in the panel turns it off). status: waiting (the
  // video is held: its 3 minutes are not voiced yet, or the dub is being prepared, or the server is away) | playing |
  // paused (the person's pause) | off. note: what the player shows while waiting, when it is not the voiced progress.
  const dubIdle = () => ({ on: false, status: 'off', tabId: null, documentId: null, video: '', title: '', job: '', prep: null, prepBody: null,
    note: '', track: false, readySent: '', posSent: null, t: 0, ahead: 0, need: 0, manifest: null, index: -1, captions: '',
    epoch: 0, masterVolume: 1, preparing: false });
  let activeDub = dubIdle();

  // What the popup shows about the dub: a line, no controls (the dub is driven from the player).
  const canChangeTranslator = () => activeDub.prep?.translation_error === true || activeDub.prep?.chatgpt_error === true;
  const dubSummary = () => ({ on: activeDub.on, status: activeDub.status, tabId: activeDub.tabId, title: activeDub.title, note: format(activeDub.note), ahead: activeDub.ahead,
    canChangeTranslator: canChangeTranslator(), captions: captionLabel(activeDub.captions), need: activeDub.need, stage: activeDub.prep?.state || '', edges: activeDub.prep?.edges?.length ? activeDub.prep.edges.at(-1) : 0,
    voiced: voicedSeconds(activeDub.prep), ...voiceResult(activeDub.prep) });
  const voiceResult = (p) => ({ voiceFailure: p?.voice_failure || '', voiceUnavailable: !!p?.voice_unavailable,
    done: p?.done || 0, total: p?.total || 0 });
  const voicedSeconds = (p) => (p?.ready || []).reduce((n, k) => n + ((p.edges[k + 1] ?? 0) - (p.edges[k] ?? 0)), 0);

  const ownsDub = (tabId, video, documentId) => activeDub.on && activeDub.tabId === tabId
    && (!video || activeDub.video === video) && (!documentId || !activeDub.documentId || activeDub.documentId === documentId);

  // What the player's button and panel show (yt.js): the dub of this video and its settings.
  const dubView = (tabId, video, documentId) => {
    const mine = ownsDub(tabId, video, documentId);
    return { uiLanguage: prefs.uiLanguage, on: mine, isThisTab: mine, status: mine ? activeDub.status : 'off', prep: mine ? activeDub.prep : null, note: mine ? format(activeDub.note) : '',
      canChangeTranslator: mine && canChangeTranslator(),
      ...voiceResult(mine ? activeDub.prep : null),
      ahead: mine ? activeDub.ahead : 0, need: mine ? activeDub.need : 0, captions: mine ? captionLabel(activeDub.captions) : '', server: service.server,
      dubLang: prefs.dubLang, dubSource: prefs.dubSource, voices: prefs.dubVoices, serverVoices: service.serverVoices, subs: prefs.subs,
      volume: prefs.dubVolume, duck: prefs.duck };
  };

  // While the dub is on, VoiceOn holds the video: it plays with an adaptive reserve from the playhead (dubGate,
  // sync.js; dub.js applies it in the page, at once on every play, seek and step). The server voices from the playhead
  // on and the rest in the background. Nothing but the switch turns the dub off: a server away, a failed job or a piece
  // that does not load are waited for and tried again, with a note on the player.
  const STAGE_NOTE = { queued: msg('preparingDub'), captions: msg('gettingCaptions'), listening: msg('listening'),
    translating: msg('translating'), awaiting_translation: msg('waitingAgent'),
    voicing: msg('voicing'), mixing: msg('preparingDub') };
  const NOTE_DOWN = msg('serviceLost');
  const NOTE_FAILED = msg('retryJob');
  const NOTE_NO_TRANSLATOR = msg('translatorFailed');   // 0.20.1; 0.21: also mid-dub
  const RETRY_MS = 5000;

  // 0.28: videos with the dub switched on, per tab (spec «озвучка запоминается за вкладкой»): it is on again when the
  // person comes back to one in that tab or reloads it; another tab with the same video plays it as it is.
  async function remember(tabId, video, on) {
    if (!video || tabId == null) return;
    const { dubTabs = {} } = await chrome.storage.session.get('dubTabs');
    const mine = dubTabs[tabId] || {};
    if (on) mine[video] = Date.now(); else delete mine[video];
    if (Object.keys(mine).length) dubTabs[tabId] = mine; else delete dubTabs[tabId];
    await chrome.storage.session.set({ dubTabs });
  }
  async function remembered(tabId, video) {
    const { dubTabs = {} } = await chrome.storage.session.get('dubTabs');
    return !!(video && dubTabs[tabId]?.[video]);
  }
  async function forgetTab(tabId) {
    const { dubTabs = {} } = await chrome.storage.session.get('dubTabs');
    if (!(tabId in dubTabs)) return;
    delete dubTabs[tabId];
    await chrome.storage.session.set({ dubTabs });
  }

  function setNote(note) {
    if (format(activeDub.note) === format(note)) return;
    activeDub.note = note;
    if (activeDub.on && activeDub.tabId != null) dubCall(activeDub, 'setNote', format(note), canChangeTranslator()).catch(() => {});
    publish();
  }

  // The dub switched on in this tab (the switch, or a remembered video shown again). One dub at a time: one in another
  // tab is switched off and forgotten there (0.28: that tab, shown again, does not take it back).
  async function dubOn({ tabId, video = '', documentId = null }, retry = false) {
    if (activeDub.on) await dubOff({ forget: activeDub.tabId !== tabId });
    const epoch = activeDub.epoch + 1;
    const dub = activeDub = { ...dubIdle(), on: true, status: 'waiting', tabId, video, documentId, epoch, retry, note: STAGE_NOTE.queued };
    publish();
    try {
      await youtube.inject(dub);
      const info = (await dubCall(dub, 'info'))?.value;
      if (!live(epoch)) return;
      if (!info || (video && info.video !== video)) return dubOff({ forget: false });
      dub.video = info.video; dub.title = info.title;
      await remember(tabId, info.video, true);
      if (!live(epoch)) return;
      await dubCall(dub, 'start', { duck: prefs.duck, subs: prefs.subs !== false, note: format(dub.note), uiLanguage: prefs.uiLanguage, epoch });
      publish();
    } catch (e) {
      if (!live(epoch)) return;
      report('dub', 'Could not start voice-over: ' + (e.message || e));
      return dubOff({ forget: false });
    }
    dubLoop(epoch).catch((e) => report('dub', e.stack || e.message || e));
  }

  // Off. forget: the person switched it off (the video is not dubbed again when shown again); else the video left the
  // tab or another tab took the dub.
  async function dubOff({ forget = true } = {}) {
    const dub = activeDub, { tabId, video, on, job, epoch } = dub;
    activeDub = { ...dubIdle(), epoch: activeDub.epoch + 1 };
    publish();
    if (!on) return;
    toPlayer({ type: 'track-stop' }).catch(() => {});
    if (tabId != null) dubCall(dub, 'stop', epoch).catch(() => {});
    if (job) { lateJobs.delete(job); cancelJob(job, video); }
    flushLateJobs();
    if (forget) await remember(tabId, video, false);
  }

  const live = (epoch) => activeDub.on && activeDub.epoch === epoch;

  const cancelling = new Map(), lateJobs = new Map();
  function cancelJob(job, video) {
    if (!cancelling.has(video)) cancelling.set(video, new Set());
    const requests = cancelling.get(video);
    const request = fetch(`${SERVER}/dub/cancel`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ job }), signal: AbortSignal.timeout(2000) }).catch(() => {});
    requests.add(request);
    request.then(() => {
      requests.delete(request);
      if (!requests.size) cancelling.delete(video);
    });
  }

  function flushLateJobs() {
    for (const [job, video] of lateJobs) {
      if (activeDub.on && activeDub.video === video && (!activeDub.job || activeDub.preparing)) continue;
      lateJobs.delete(job);
      if (!activeDub.on || activeDub.job !== job) cancelJob(job, video);
    }
  }

  function acceptPrepared(dub, result) {
    if (live(dub.epoch)) return true;
    if (result.job && !['new', 'ready', 'partial', 'error', 'stopped'].includes(result.state)) {
      lateJobs.set(result.job, dub.video);
      flushLateJobs();
    }
    return false;
  }

  // The body sent to /dub/prepare: the settings now, the playhead, and the captions taken in the page if this dub is
  // not made yet (YouTube gives them to its own player only; docs/spec/video-dub.md, «Субтитры со страницы»).
  async function prepareBody(dub) {
    const info = (await dubCall(dub, 'info').catch(() => null))?.value;
    const lang = VoiceOnMenu.supportsTarget(prefs.dubLang) ? prefs.dubLang : VoiceOnMenu.defaultTarget;
    const voice = VoiceOnMenu.isVoice(prefs.dubVoices?.[lang], lang) ? prefs.dubVoices[lang] : undefined;
    const source = prefs.dubSource?.video === dub.video ? prefs.dubSource.source : '';
    return { video: dub.video, lang, ...(source && !(VoiceOnUI.storeVideo && source === 'whisper') ? { source } : {}), ...(voice ? { voice } : {}),
      ...(dub.retry ? { retry: true } : {}), pos: info?.at || 0 };
  }

  async function prepare(body) {
    const r = await fetch(`${SERVER}/dub/prepare`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body) });
    const d = await r.json().catch(() => ({}));
    return r.ok ? d : { detail: d.detail || String(r.status), status: r.status };
  }

  // Ask the server for the dub until it takes it: a server away is waited for, a refusal is tried again.
  async function startJob(epoch) {
    if (!live(epoch)) return null;
    const dub = activeDub;
    dub.preparing = true;
    try {
      while (live(epoch)) {
        try {
          const body = dub.prepBody || await prepareBody(dub);
          // The server gives identical requests the same job ID. An earlier cancel must reach it first.
          await Promise.all(cancelling.get(dub.video) || []);
          if (!live(epoch)) return null;
          let d = await prepare({ ...body, check: true });
          if (!acceptPrepared(dub, d)) return null;
          if (!d.detail && d.state === 'new') {
            setNote(STAGE_NOTE.captions);
            const captions = (!VoiceOnUI.storeVideo && d.youtube_captions === false) || body.source === 'whisper' ? null : await captionsOf(dub.tabId,
              { lang: body.lang, source: body.source || '', ...(d.youtube_translate === false || d.translator === 'chrome' ? { draft: false } : {}) }, { documentId: dub.documentId });
            if (!live(epoch)) return null;
            if (VoiceOnUI.storeVideo && !captions?.segments?.length) {
              dub.prep = { state: 'error', done: 0, total: 0 };
              setNote(msg('noCaptions'));
              return null;
            }
            dub.prepBody = { ...body, ...(captions ? { captions } : {}),
              ...(d.translator === 'chrome' ? { translator: 'chrome' } : {}) };
            d = await prepare(dub.prepBody);
            if (!acceptPrepared(dub, d)) return null;
          } else dub.prepBody = body;
          if (!d.detail) { dub.job = d.job; dub.prep = d; publish(); return d; }
          report('dub', 'Could not start voice-over: ' + d.detail);
          if (d.status === 503 && /OmniVoice/i.test(d.detail)) {
            dub.prep = { state: 'error', error: d.detail, voice_failure: 'error', voice_unavailable: true, done: 0, total: 0 };
            setNote(msg('gpuHint'));
            return null;
          }
          setNote(NOTE_FAILED);
        } catch {
          if (!live(epoch)) return null;
          setNote(NOTE_DOWN);
        }
        await sleep(RETRY_MS);
      }
      return null;
    } finally {
      dub.preparing = false;
      flushLateJobs();
    }
  }

  // One batch in flight. The server owns the cursor so a restarted worker resumes at the right phrase.
  async function chromeBatch(epoch, { job, translation }) {
    const { source, target, received, lines: total } = translation;
    if (received >= total) { await sleep(100); return; }
    const current = () => live(epoch) && activeDub.job === job;
    let error = 'chromeFailed';
    try {
      const r = await fetch(SERVER + '/dub/lines?job=' + job + '&start=' + received + '&count=all');
      const batch = await r.json();
      if (!current()) return;
      if (!r.ok || batch.state !== 'awaiting_translation' || batch.received !== received) {
        await sleep(250);
        return;
      }
      const result = await youtube.translateChrome(activeDub, source, target, batch.lines,
        received + batch.lines.length === total);
      if (!current()) return;
      if (result?.wait) {
        setNote(msg('chromeLoading'));
        await sleep(500);
        return;
      }
      if (result?.error === 'chromeUnavailable') error = result.error;
      if (result?.lines?.length === batch.lines.length && batch.lines.length) {
        const sent = await fetch(SERVER + '/dub/translate', { method: 'POST',
          headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ job, lines: result.lines }) });
        if (!current()) return;
        if (sent.ok) {
          setNote(msg('chromeProgress', { done: received + batch.lines.length, total }));
          return;
        }
        if (sent.status === 409) { await sleep(250); return; } // stale batch, read the cursor again
      }
    } catch { /* stop locally, never retry with another provider */ }
    if (!current()) return;
    cancelJob(job, activeDub.video);
    activeDub.prep = { state: 'error', chromeFailed: true };
    setNote(msg(error, { pair: source + ' → ' + target }));
    return 'failed';
  }

  // Follows the job on the server and gives the player and the page each new piece, until the whole dub is made. The
  // state is saved as it changes, so a worker woken after sleep picks this up again (restore). A server restarted
  // meanwhile has forgotten the job: it is asked again (the work done is in its caches).
  async function dubLoop(epoch) {
    if (!activeDub.job && !await startJob(epoch)) return;
    let away = 0;
    for (;;) {
      if (!live(epoch)) return;
      let r = null;
      try { r = await fetch(`${SERVER}/dub/status?job=${activeDub.job}`); } catch {}
      if (!live(epoch)) return;
      if (!r) { if (++away >= 3) setNote(NOTE_DOWN); await sleep(Math.min(5000, 1000 * away)); continue; }
      away = 0;
      if (r.status === 404) {                                        // the server was restarted
        if (!await startJob(epoch) || !live(epoch)) return;
        dropTrack(); publish(); continue;
      }
      const d = await r.json().catch(() => null);
      if (!live(epoch)) return;
      if (!d?.state) { await sleep(1000); continue; }
      if (d.state === 'awaiting_translation' && d.translation?.provider === 'chrome') {
        activeDub.prep = d;
        if (activeDub.note?.key !== 'chromeLoading') {
          setNote(msg('chromeProgress', { done: d.translation.received, total: d.translation.lines }));
        }
        if (await chromeBatch(epoch, d) === 'failed') return;
        continue;
      }
      if (d.voice_failure === 'error') {
        activeDub.prep = d;
        activeDub.status = 'waiting';
        dropTrack();
        await dubCall(activeDub, 'setReady', [], [], false).catch(() => {});
        if (!live(epoch)) return;
        setNote(msg('phrasesFailed'));
        publish();
        return;
      }
      if (d.state === 'error') {                                     // tried again; the pieces made are kept on disk
        if (activeDub.track) {
          dropTrack();
          await dubCall(activeDub, 'setReady', [], [], false).catch(() => {});
          if (!live(epoch)) return;
        }
        report('dub', 'Voice-over not ready: ' + d.error);
        if (d.chatgpt_error) {
          const reasons = {
            signin:'chatgptAuth', permission:'chatgptAuth', disconnected:'chatgptAuth',
            model:'chatgptModel', limit:'chatgptLimit', rate:'chatgptRate',
            network:'chatgptNetwork', interrupted:'chatgptNetwork', unavailable:'chatgptUnavailable',
            incomplete:'chatgptIncomplete', invalid_script:'chatgptInvalid', length:'chatgptLength',
            filtered:'chatgptFiltered', empty:'chatgptIncomplete'
          };
          activeDub.prep = d;
          activeDub.status = 'waiting';
          setNote(msg(reasons[d.chatgpt_reason] || 'chatgptFailed'));
          publish();
          return;
        }
        if (d.translation_error) {
          activeDub.prep = d;
          activeDub.status = 'waiting';
          const reasons = {local_unreachable:'localUnreachable', api_unreachable:'apiUnreachable',
            api_http:'apiFailed', api_auth:'apiAuth', rate:'apiRate', timeout:'apiTimeout',
            invalid_script:'translationInvalid', wrong_language:'translationLanguage'};
          setNote(msg(reasons[d.translation_reason] || 'fullTranslationFailed'));
          publish();
          return;
        }
        setNote(/does not translate|not translated/.test(d.error || '') ? NOTE_NO_TRANSLATOR : NOTE_FAILED);
        await sleep(RETRY_MS);
        if (!live(epoch)) return;
        if (!await startJob(epoch)) return;
        continue;
      }
      if (JSON.stringify(d) !== JSON.stringify(activeDub.prep)) { activeDub.prep = d; publish(); }
      if (d.download) {
        const names = {qwen:'Qwen3 Ukrainian', whisper:'Whisper large-v3', gemma:'Gemma 4 12B'};
        setNote(msg('modelDownloading', {model:names[d.download.name], percent:d.download.percent}));
      } else if (d.edges?.length) await givePieces(epoch, d);
      else setNote(STAGE_NOTE[d.state] || STAGE_NOTE.queued);
      if ((d.state === 'ready' || d.state === 'partial') && activeDub.track) return;
      await sleep(1000);
    }
  }

  // Chrome closes an offscreen document after 30 s without sound (the video held for its dub, or paused), and the track
  // with it: the player is made again with the track, at the playhead, the next time the video reports.
  let reopening = false;
  function reopenTrack() {
    if (!activeDub.on || !activeDub.track || !activeDub.prep?.edges?.length || reopening) return;
    reopening = true;
    dropTrack();
    givePieces(activeDub.epoch, activeDub.prep).catch(() => {}).finally(() => { reopening = false; });
  }

  function dropTrack() {
    if (activeDub.track) toPlayer({ type: 'track-stop' }).catch(() => {});
    activeDub.track = false; activeDub.readySent = '';
  }

  // The pieces made so far: to the player (it loads the ones around the playhead) and to the page (the gate and the
  // lowered sound go by them), and the subtitles of the new part.
  async function givePieces(epoch, d) {
    if (!live(epoch)) return;
    if (d.whole) return giveWhole(epoch, d);
    const dub = activeDub, job = dub.job;
    if (!activeDub.track) {
      await ensureOffscreen();
      const at = (await dubCall(dub, 'info').catch(() => null))?.value?.at || 0;
      if (!live(epoch)) return;
      await toPlayer({ type: 'track-open', base: `${SERVER}/dub/piece?job=${job}`, volume: dubVolume(), pos: at });
      if (!live(epoch)) return;
      activeDub.track = true; activeDub.readySent = '';
    }
    const final = d.state === 'ready' || d.state === 'partial';
    const sig = JSON.stringify([job, d.edges, d.ready, final, d.holds || {}]);
    if (sig === activeDub.readySent) return;
    activeDub.readySent = sig;
    setNote('');                                                     // the page shows the voiced progress itself
    toPlayer({ type: 'track-more', edges: d.edges, ready: d.ready, final, holds: d.holds || {} }).catch(() => {});
    const skipped = new Set(d.skipped || []);
    await dubCall(dub, 'setReady', d.edges, d.ready.filter(k => !skipped.has(k)), final, d.voice_cost ?? null).catch(() => {});
    phrasesOf(dub, job).catch(() => {});
  }

  // 0.19 («Целая дорожка»): the whole video is voiced first, then played as one file. Until then the page holds the
  // video with the share voiced; then the player takes the file from the playhead and the page lets the video go.
  function wholeNote(d) {
    if (d.state !== 'voicing' || !d.total) return STAGE_NOTE[d.state] || STAGE_NOTE.queued;
    const percent = Math.floor(100 * (d.done || 0) / d.total);
    return d.eta_s > 0 ? msg('voiceEta', { percent, minutes: Math.max(1, Math.round(d.eta_s / 60)) }) : msg('voicePercent', { percent });
  }
  async function giveWhole(epoch, d) {
    const dub = activeDub, job = dub.job;
    if (d.state !== 'ready' && d.state !== 'partial') {
      setNote(wholeNote(d));
      if (activeDub.readySent !== 'wait') { activeDub.readySent = 'wait'; await dubCall(dub, 'setReady', [], [], false).catch(() => {}); }
      return;
    }
    if (!activeDub.track) {
      setNote(msg('loadingDub'));
      await ensureOffscreen();
      const at = (await dubCall(dub, 'info').catch(() => null))?.value?.at || 0;
      if (!live(epoch)) return;
      await toPlayer({ type: 'track-whole', url: `${SERVER}/dub/track?job=${job}`, volume: dubVolume(), pos: at });
      if (!live(epoch)) return;
      activeDub.track = true; activeDub.readySent = '';
    }
    const sig = JSON.stringify([job, 'whole']);
    if (sig === activeDub.readySent) return;
    activeDub.readySent = sig;
    setNote('');
    const edges = d.voice_edges || d.edges;
    const skipped = new Set(d.skipped || []);
    const voiced = edges.slice(1).map((_, k) => k).filter(k => !skipped.has(k));
    await dubCall(dub, 'setReady', edges, voiced, true).catch(() => {});
    phrasesOf(dub, job).catch(() => {});
  }

  function captionLabel(captions) {
    if (!captions || typeof captions === 'string') return captions || '';
    const name = VoiceOnUI.languageName(captions.language);
    const source = captions.asr ? [name, 'Whisper'].filter(Boolean).join(' · ')
      : captions.auto && name ? t('autoCaptions', { name }) : name;
    let translation = '';
    if (captions.route === 'youtube') translation = t(captions.failed ? 'youtubeFallback' : 'youtubeTranslation');
    if (captions.route === 'captions') translation = t('unchangedText');
    if (captions.route === 'translator') {
      const providers = { chatgpt: 'ChatGPT', chrome: 'Chrome Translator', agent: t('agentTranslation'), claude: 'Claude Code',
        groq: 'Groq', local: t('modelTranslation'), openai: t('apiTranslation') };
      const provider = Object.hasOwn(providers, captions.provider) && providers[captions.provider];
      const by = [provider, captions.model].filter(Boolean).join(' · ');
      if (captions.suffix && provider) translation = t('mixedTranslation', { by });
      else translation = provider ? t(captions.draft ? 'draftRevised' : 'translatedWith', { by }) : t('translatorUnknown');
    }
    return [source, translation].filter(Boolean).join(' · ');
  }

  async function phrasesOf(dub, job) {
    const m = await (await fetch(`${SERVER}/dub/manifest?job=${job}`)).json();
    if (!live(dub.epoch) || activeDub.job !== job) return;
    activeDub.manifest = m.phrases;
    // Cached audio can outlive the selection that made it. Use only the track's own metadata.
    const c = m.captions || {};
    activeDub.captions = { language: c.language, auto: c.auto, asr: !!c.asr, route: m.route || c.route,
      provider: c.provider || m.translated_by, model: c.model, draft: !!c.youtube_draft, suffix: !!c.youtube_suffix, failed: !!c.translator_failed };
    publish();
    await dubCall(dub, 'setPhrases', m.phrases.map((p) => ({ start: p.start, duration: p.duration, text: p.text })));
  }

  // Send the film position after a seek or every 10 seconds. It prioritizes synthesis and
  // tells the cache that a finished dub is still in use, including while the viewer is paused.
  function tellPosition(t, paused = false) {
    if (!activeDub.job) return;
    const now = Date.now(), p = activeDub.posSent;
    const expected = p ? p.t + (paused ? 0 : (now - p.at) / 1000) : null;
    if (p && Math.abs(t - expected) < 3 && now - p.at < 10000) return;
    activeDub.posSent = { t, at: now };
    fetch(`${SERVER}/dub/position`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ job: activeDub.job, t }) }).catch(() => {});
  }

  // dub.js reports the video: where it is, whether it waits for its dub or is paused, and how much is voiced ahead.
  const dubVolume = () => prefs.dubVolume * activeDub.masterVolume;
  function dubSync({ t, rate, paused, sent, waiting, ad, ahead = 0, need = 0, holding = false, masterVolume }) {
    if (Number.isFinite(masterVolume) && masterVolume !== activeDub.masterVolume) {
      activeDub.masterVolume = masterVolume;
      toPlayer({ type: 'track-set', volume: dubVolume() }).catch(() => {});
    }
    const epoch = activeDub.epoch;
    toPlayer({ type: 'track-sync', t, rate, paused, sent, ad }).catch(() => { if (live(epoch)) reopenTrack(); });
    if (ad) { tellPosition(activeDub.t, true); return; }
    tellPosition(t, paused);
    activeDub.t = t; activeDub.ahead = ahead; activeDub.need = need;
    const st = waiting ? 'waiting' : paused && !holding ? 'paused' : 'playing';   // the wait at a seam is playing
    if (st !== activeDub.status) { activeDub.status = st; publish(); }
  }

  // The panel changed what the dub is made of: a new dub from the playhead, held like the first one.
  async function dubRemake() {
    if (!activeDub.on) return;
    const dub = activeDub;
    await dubOff({ forget: false });
    await dubOn(dub);
  }

  // Serialize ownership changes while the player script is injected and the tab's choices are saved.
  let dubTransition = Promise.resolve();
  function changeDub(change) {
    const transition = dubTransition.then(change);
    dubTransition = transition.catch(() => {});
    return transition;
  }

  async function handle(msg, sender) {
    const tab = sender.tab?.id;
    const owner = { tabId: tab, video: msg.pageVideo ?? (msg.type === 'dub-set' ? undefined : msg.video), documentId: sender.documentId };
    const owns = () => ownsDub(tab, owner.video, owner.documentId) && (msg.epoch == null || activeDub.epoch === msg.epoch);
    const panelState = () => dubView(tab, owner.video, owner.documentId);
    switch (msg.type) {
      case 'dub-switch':                          // on or off, like captions
        if (tab != null) await changeDub(() => owns() ? dubOff() : dubOn(owner));
        return panelState();
      case 'dub-retry':
        await changeDub(async () => {
          if (!owns() || !(activeDub.prep?.voice_failure || canChangeTranslator())) return;
          await dubOff({ forget: false });
          await dubOn(owner, true);
        });
        return panelState();
      case 'dub-here':                            // yt.js: this visible tab shows this video now
        if (tab != null && msg.video) await changeDub(async () => {
          if (activeDub.on && activeDub.tabId === tab && !owns()) await dubOff({ forget: false });
          if (await remembered(tab, msg.video) && !(owns() &&
            (await dubCall(activeDub, 'info').catch(() => null))?.value?.on)) await dubOn(owner);
        });
        return panelState();
      case 'dub-left':
        await changeDub(async () => { if (owns()) await dubOff({ forget: false }); });
        return panelState();
      case 'dub-voices':
        await platform.checkServer();
        return panelState();
      case 'dub-tracks': return tab == null ? null : youtube.tracks(owner);
      case 'dub-copy': {                          // 0.29: the panel copies the captions the dub would take
        if (tab == null) return null;
        const source = prefs.dubSource.video && prefs.dubSource.video === msg.video ? prefs.dubSource.source : '';
        if (source === 'whisper') return { none: true, whisper: true };
        const c = await captionsOf(tab, { lang: prefs.dubLang, source, draft: false }, { errors: true, documentId: owner.documentId });
        if (c?.error) return { error: c.error };   // 0.29.1: they are there, they were not had: not "none"
        const text = c?.segments ? VoiceOnMenu.captionsText(c.segments) : '';
        return text ? { language: c.language, auto: !!c.auto, words: VoiceOnMenu.words(text), text } : { none: true };
      }
      case 'dub-set': {                           // the panel: {lang | source | voice | duck | volume | subs}
        const active = owns();
        let remake = false;
        if (VoiceOnMenu.supportsTarget(msg.lang) && msg.lang !== prefs.dubLang) {
          prefs.dubLang = msg.lang;
          if (msg.lang === 'uk' && !prefs.dubVoices.uk?.startsWith('omnivoice:') &&
              service.serverVoices?.uk?.some(v => v.startsWith('qwen-uk:'))) {
            void modelAction('qwen', 'download');
          }
          const changes = { dubLang: prefs.dubLang };
          if (VoiceOnUI.publicVideo) {
            changes.uiLanguage = prefs.uiLanguage = VoiceOnUI.setLanguage(msg.lang);
            updateLanguage();
            chrome.action.setTitle({ title: t('videoActionTitle') });
          }
          await chrome.storage.local.set(changes);
          remake = true;
        }
        if (msg.source != null) { prefs.dubSource = { video: msg.video || '', source: msg.source }; remake = true; }
        if (msg.voice) {
          const lang = msg.voiceLang || prefs.dubLang;
          if (lang === 'uk' && msg.voice.startsWith('qwen-uk:')) void modelAction('qwen', 'download');
          prefs.dubVoices = { ...prefs.dubVoices, [lang]: msg.voice };
          await chrome.storage.local.set({ dubVoices: prefs.dubVoices, ...(lang === 'uk' ? {ukEngineChosen: true} : {}) });
          remake ||= lang === prefs.dubLang;
        }
        if (msg.duck != null) {
          prefs.duck = msg.duck; chrome.storage.local.set({ duck: prefs.duck });
          if (active) dubCall(activeDub, 'setDuck', prefs.duck).catch(() => {});
        }
        if (msg.subs != null) {                 // our translated subtitles over the video: on or off
          prefs.subs = !!msg.subs; chrome.storage.local.set({ subs: prefs.subs });
          if (active) dubCall(activeDub, 'setSubs', prefs.subs).catch(() => {});
        }
        if (msg.volume != null) {
          prefs.dubVolume = msg.volume; chrome.storage.local.set({ dubVolume: prefs.dubVolume });
          toPlayer({ type: 'track-set', volume: dubVolume() }).catch(() => {});
        }
        if (remake && active) await changeDub(async () => { if (owns()) await dubRemake(); });
        else publish();
        return panelState();
      }
      case 'dub-sync': if (owns()) dubSync(msg); break;
      case 'seam':                                // the player reached the end of piece k and plays its hold (0.17)
        if (activeDub.on && activeDub.tabId != null) dubCall(activeDub, 'seamHold', msg.k, msg.at).catch(() => {});
        break;
      case 'dub-hold-stop':
        if (owns()) toPlayer({ type: 'hold-stop' }).catch(() => {});
        break;
      case 'hold-done':                           // the player: the voice at the seam finished (or could not play)
        if (activeDub.on && activeDub.tabId != null) dubCall(activeDub, 'seamDone').catch(() => {});
        break;
      case 'track-error':                         // the player could not take a piece: open the track again
        report('player', msg.message);
        if (activeDub.on && activeDub.prep?.voice_failure !== 'error') { dropTrack(); if (activeDub.prep) givePieces(activeDub.epoch, activeDub.prep).catch(() => {}); }
        break;
    }
  }

  async function tabUpdated(tabId, address) {
    const dub = activeDub;
    if (!dub.on || dub.tabId !== tabId) return;
    const url = new URL(address);
    if (url.hostname === 'www.youtube.com' && ytVideoId(url) === dub.video) return;
    await changeDub(async () => { if (activeDub === dub) await dubOff({ forget: false }); });
  }

  function tabRemoved(tabId) {
    return changeDub(async () => {
      if (activeDub.on && tabId === activeDub.tabId) await dubOff({ forget: false });
      await forgetTab(tabId);
    });
  }

  function restore(saved) {
    activeDub = { ...dubIdle(), ...(saved || {}), preparing: false };
    activeDub.note = VoiceOnUI.fromPrevious(activeDub.note, ['preparingDub', 'gettingCaptions', 'listening', 'translating',
      'waitingAgent', 'voicing', 'serviceLost', 'retryJob', 'translatorFailed', 'phrasesFailed', 'loadingDub', 'voiceEta', 'voicePercent']);
    if (activeDub.prep?.voice_unavailable) activeDub.note = msg('gpuHint');
    if (typeof activeDub.captions === 'string' && activeDub.captions) {
      const [source, by] = activeDub.captions.split(' · ');
      const track = VoiceOnUI.fromPrevious(source, ['autoCaptions']);
      const route = VoiceOnUI.fromPrevious(by, ['youtubeTranslation', 'ownTranslation']);
      activeDub.captions = { language: track?.args?.name || source, auto: track?.key === 'autoCaptions',
        route: { youtubeTranslation: 'youtube', ownTranslation: 'translator' }[route?.key] };
    }
  }

  function resumePolling() {
    if (activeDub.on && activeDub.tabId != null && !activeDub.prep?.chromeFailed && !activeDub.prep?.chatgpt_error && !activeDub.prep?.translation_error && activeDub.prep?.voice_failure !== 'error') {
      dubLoop(activeDub.epoch).catch(() => {});
    }
  }

  function updateLanguage() {
    if (activeDub.on) dubCall(activeDub, 'setLanguage', prefs.uiLanguage, format(activeDub.note), canChangeTranslator()).catch(() => {});
  }

  return { restore, resumePolling, updateLanguage, snapshot: () => ({ ...activeDub, manifest: null }), summary: dubSummary,
    panel: dubView, get video() { return activeDub.video; }, handle, tabUpdated, tabRemoved };
}
