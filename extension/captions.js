// The video's captions and YouTube's own translation of them, taken in the YouTube page (docs/spec/video-dub.md,
// "Субтитры со страницы"). YouTube no longer gives captions to a plain request (the server gets RequestBlocked, a
// fetch of the track's baseUrl comes back empty): only the player asks for them, with a token (pot). So the player
// is asked to show the track, the address it used is read from the page's resource timings, and the same address is
// asked again for the whole track as JSON (fmt=json3) and for its machine translation (tlang).
//
// pageCaptions runs in the page's MAIN world (chrome.scripting.executeScript with func), so it has no closures:
// everything it needs is inside it. Answers null when the video has no captions, {error} when they could not be had
// (it goes to the error log); the server then gets the captions its own way or recognises the speech.

/* exported pageCaptions */
async function pageCaptions(want) {
  const p = document.getElementById(/^\/shorts\//.test(location.pathname) ? 'shorts-player' : 'movie_player');   // 0.26: Shorts
  const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms));
  const pr = p && p.getPlayerResponse && p.getPlayerResponse();
  const list = (pr && pr.captions && pr.captions.playerCaptionsTracklistRenderer
    && pr.captions.playerCaptionsTracklistRenderer.captionTracks) || [];
  if (!list.length || !p.setOption) return null;
  const tracks = list.map((t) => ({ code: t.languageCode, auto: t.kind === 'asr' }));
  const base = (c) => (c || '').split('-')[0];
  // 0.23.1: captions written by people always come before automatic ones. YouTube lists automatic tracks in about
  // twenty languages for a video it has dubbed itself (Z0Ubfm9CkUo: «Russian (auto-generated)» was taken as captions
  // in the language to hear though the author's English captions were there; Klx1qc6Trac: automatic `en` was taken
  // before the author's `en-US`). Such a track is the text of YouTube's dub, with the dub's times, not the speaker's.
  // The order: the track asked for; the author's captions in the language to hear; the author's captions of the
  // speech, else any of the author's; the automatic track of the speech.
  // The language of the speech: the audio track that is not YouTube's dub (ids end in .10; the original was
  // en-US.4), else the player's default audio track, else the only automatic track.
  const tl = pr.captions.playerCaptionsTracklistRenderer;
  const audio = (tl.audioTracks || []).map((a) => String(a.audioTrackId || ''));
  const own = audio.filter((id) => id && !/\.10$/.test(id));
  const autos = tracks.filter((t) => t.auto);
  const speech = base((own.length === 1 ? own[0] : audio[tl.defaultAudioTrackIndex] || '').split('.')[0])
    || (autos.length === 1 ? base(autos[0].code) : '');
  const by = (code, auto) => tracks.find((t) => t.code === code && t.auto === auto)
    || tracks.find((t) => base(t.code) === base(code) && t.auto === auto);
  const track = (want.source && (by(want.source, false) || by(want.source, true)))
    || by(want.lang, false)
    || (speech && by(speech, false)) || tracks.find((t) => !t.auto)
    || (speech ? by(speech, true) : by(want.lang, true)) || autos[0] || tracks[0];
  if (!track) return null;

  const before = p.getOption('captions', 'track');
  // the page's resource timing buffer (250 entries) is long full on YouTube: new requests are seen by an observer
  const asked = performance.getEntriesByType('resource').map((e) => e.name);
  const seen = new Set(asked);
  const obs = new PerformanceObserver((l) => { for (const e of l.getEntries()) asked.push(e.name); });
  obs.observe({ type: 'resource' });
  try {
    p.loadModule('captions');
    let item = null;
    for (let i = 0; i < 8 && !item; i++) {                     // the module's track list, if it gives one, comes a moment later
      const tl = p.getOption('captions', 'tracklist') || [];
      item = tl.find((t) => t.languageCode === track.code && (t.kind === 'asr') === track.auto) || null;
      if (!item) await sleep(100);
    }
    // 0.21: the player does not ask YouTube again for the track it already shows (the person has these captions on),
    // and its first request is long gone from the resource timings: switched off first, it asks again
    if (before && before.languageCode) { p.setOption('captions', 'track', {}); await sleep(100); }
    p.setOption('captions', 'track', item || { languageCode: track.code });
    let url = null;
    for (let i = 0; i < 80 && !url; i++) {                    // the player asks for the track with its token
      const hit = asked
        .filter((n) => n.includes('/api/timedtext') && n.includes('pot=')
          && new URL(n).searchParams.get('lang') === track.code && !new URL(n).searchParams.get('tlang'));
      // 0.29.1: an address asked before this call is taken only after 3 s without a new one: its token may have run
      // out, and YouTube answers it with nothing (2026-12-11, "YouTube gave no en-US captions to the page")
      url = hit.find((n) => !seen.has(n)) || (i >= 30 ? hit.at(-1) : null) || null;
      if (!url) await sleep(100);
    }
    if (!url) return { error: `the player did not ask YouTube for the ${track.code} captions in 8 s` };
    // Step 1 of the dub (docs/how-dub-works.md): caption lines as YouTube shows them, 2-5 s each, often half a
    // sentence; auto captions also carry each word's time (used by phrases.by_words on the server).
    const events = async (tlang) => {
      const u = new URL(url);
      u.searchParams.set('fmt', 'json3');
      if (tlang) u.searchParams.set('tlang', tlang); else u.searchParams.delete('tlang');
      const r = await fetch(u, { credentials: 'include' });
      const text = r.ok ? await r.text() : '';
      if (!text) return null;
      return (JSON.parse(text).events || []).filter((e) => e.segs).map((e) => {
        const line = { start: e.tStartMs / 1000, duration: (e.dDurationMs || 0) / 1000,
          text: e.segs.map((s) => s.utf8 || '').join('').replace(/\s+/g, ' ').trim() };
        // 0.20: auto captions give the time of every word (tOffsetMs); the server cuts phrases where speech stops
        const words = e.segs.filter((s) => (s.utf8 || '').trim()).map((s) => ({ t: (e.tStartMs + (s.tOffsetMs || 0)) / 1000, w: s.utf8.trim() }));
        if (words.length > 1 || e.segs.some((s) => s.tOffsetMs)) line.words = words;
        return line;
      }).filter((e) => e.text);
    };
    const segments = await events(null);
    if (!segments || !segments.length) return { error: `YouTube gave no ${track.code} captions to the page` };
    const translate = want.draft !== false && want.lang && base(want.lang) !== base(track.code);   // 0.29: a copy needs none
    const draft = translate ? await events(want.lang).catch(() => null) : null;
    return { language: track.code, auto: track.auto, segments, ...(draft && draft.length ? { draft } : {}) };
  } catch (e) {
    return { error: String((e && e.stack) || e) };
  } finally {
    obs.disconnect();
    try {                                                     // the captions on screen as the person had them
      if (before && before.languageCode) p.setOption('captions', 'track', before);
      else { p.setOption('captions', 'track', {}); p.unloadModule('captions'); }
    } catch (e) { /* the player went away */ }
  }
}
