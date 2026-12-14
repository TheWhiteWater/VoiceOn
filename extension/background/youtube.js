// Calls into the particular YouTube document that owns a dub.
function createYouTubePage({ callIn, sleep, report }) {
  const dubTarget = ({ tabId, documentId }) => ({ tabId, ...(documentId ? { documentIds: [documentId] } : {}) });
  const dubCall = (dub, name, ...args) => callIn(dubTarget(dub), '__voiceOnDub', name, args);

  function inject(owner) {
    return chrome.scripting.executeScript({ target: dubTarget(owner), files: ['ui.js', 'sync.js', 'dub.js'] });
  }

  // The video's captions and YouTube's translation of them, taken in the page (extension/captions.js), or null.
  async function captionsOf(tabId, want, { errors = false, documentId } = {}) {
    const run = chrome.scripting.executeScript({ target: dubTarget({ tabId, documentId }), world: 'MAIN', func: pageCaptions, args: [want] })
      .then(async ([r]) => (await r?.result) || null).catch((e) => ({ error: e.message || String(e) }));
    const got = await Promise.race([run, sleep(15000).then(() => ({ error: 'no answer from the page in 15 s' }))]);
    if (got?.error) { report('captions', got.error); return errors ? got : null; }   // the dub goes on: the server gets them its own way
    return got;
  }

  async function tracks(owner) {
    const [r] = await chrome.scripting.executeScript({ target: dubTarget(owner), world: 'MAIN',
      func: () => {
        const res = document.getElementById(/^\/shorts\//.test(location.pathname) ? 'shorts-player' : 'movie_player')?.getPlayerResponse?.();
        const list = res?.captions?.playerCaptionsTracklistRenderer?.captionTracks || [];
        return { video: res?.videoDetails?.videoId || '', tracks: list.map((t) => ({ code: t.languageCode,
          name: t.name?.simpleText || (t.name?.runs || []).map((x) => x.text).join('') || t.languageCode,
          auto: t.kind === 'asr' })) };
      } }).catch(() => [null]);
    return r?.result || null;
  }

  async function translateChrome(dub, source, target, lines, last) {
    const [r] = await chrome.scripting.executeScript({ target: dubTarget(dub),
      func: (...args) => window.__voiceOnDub.translateChrome(...args),
      args: [dub.epoch, source, target, lines, last] });
    return await r?.result;
  }

  return { dubCall, captionsOf, inject, tracks, translateChrome };
}
