// A tiny watch page supplies the native media element and YouTube's SPA navigation events.
// VoiceOn's button, content scripts, worker, offscreen player and settings run unchanged.
import {eventually, launchVoiceOn, sampleWav, withExtensionDocument} from './ui-browser.mjs';

const durations = {filmA000001: 31, filmB000001: 37, filmC000001: 43};
const ready = duration => ({state: 'ready', done: 1, total: 1, edges: [0, duration], ready: [0], whole: true});
const playerPage = `<!doctype html><title>Video</title>
<div id="movie_player" style="position:relative;height:390px"><video></video>
<div class="ytp-right-controls" style="position:absolute;bottom:0"></div></div>
<nav><a href="?v=filmA000001">Film A</a> <a href="?v=filmB000001">Film B</a> <a href="?v=filmC000001">Film C</a></nav>
<button id="play-original">Play the original</button>
<script>
const original = document.querySelector('video');
let currentClip, sequence = 0;
async function loadFilm() {
  const request = ++sequence;
  const id = new URL(location.href).searchParams.get('v');
  document.title = id;
  const bytes = await (await fetch('/test-clip/' + id)).blob();
  if (request !== sequence) return;
  if (currentClip) URL.revokeObjectURL(currentClip);
  currentClip = URL.createObjectURL(bytes);
  original.src = currentClip;
  document.dispatchEvent(new Event('yt-navigate-finish'));
}
document.querySelector('nav').onclick = async e => {
  if (!e.target.matches('a')) return;
  e.preventDefault();
  document.dispatchEvent(new Event('yt-navigate-start'));
  history.pushState({}, '', e.target.href);
  await loadFilm();
  original.play().catch(() => {});
};
onpopstate = async () => {
  document.dispatchEvent(new Event('yt-navigate-start'));
  await loadFilm();
  original.play().catch(() => {});
};
document.querySelector('#play-original').onclick = () => original.play();
loadFilm();
</script>`;

export async function videoJourneys(t, {measureSound = false, firstPiece = null} = {}) {
  const {api, context, base} = await launchVoiceOn(t);
  const clips = Object.fromEntries(Object.entries(durations).map(([id, seconds]) => [id, sampleWav(seconds)]));
  const status = Object.fromEntries(Object.entries(durations).map(([id, seconds]) => [id, ready(seconds)]));
  const jobs = new Map(), pending = new Map(), uncached = new Set();
  const prepares = [], cancels = [], trackReads = [];
  // Gate only one matching HTTP response; the browser can keep doing everything else.
  function holdResponse(path, film) {
    const gate = {};
    gate.waitForRequest = () => eventually(() => gate.requested, 'No request for ' + path + ' on ' + film);
    gate.open = new Promise(resolve => { gate.release = resolve; });
    gate.sent = new Promise(resolve => { gate.finish = resolve; });
    pending.set(path + film, gate);
    return gate;
  }
  api.handleRequest = async ({url, body, response, json}) => {
    if (!url.pathname.startsWith('/dub/')) return false;
    let job = url.searchParams.get('job') || body.job;
    if (url.pathname === '/dub/prepare') {
      job = 'job-' + body.video;
      if (body.check && uncached.has(body.video)) {
        json(200, {job, state: 'new'});
        return true;
      }
      uncached.delete(body.video);
      prepares.push(body.video);
      jobs.set(job, body.video);
    }
    const film = jobs.get(job);
    const gate = pending.get(url.pathname + film);
    if (gate) {
      pending.delete(url.pathname + film);
      response.once('finish', gate.finish);
      response.once('close', gate.release);
      gate.requested = true;
      await gate.open;
    }
    if (response.destroyed) return true;
    switch (url.pathname) {
      case '/dub/prepare':
      case '/dub/status':
        json(200, {job, ...status[film]}); break;
      case '/dub/piece':
        if (!firstPiece || url.searchParams.get('i') !== '0') { json(404, {}); break; }
        response.writeHead(200, {'Content-Type': 'audio/mp4'});
        response.end(firstPiece); break;
      case '/dub/track':
        trackReads.push(film);
        response.writeHead(200, {'Content-Type': 'audio/wav'});
        response.end(clips[film]); break;
      case '/dub/manifest':
        json(200, {phrases: [{start: 0, duration: durations[film], text: 'Translation ' + film}]}); break;
      case '/dub/cancel':
        cancels.push(film);
        json(200, {}); break;
      case '/dub/position':
        json(200, {}); break;
      default:
        json(404, {}); break;
    }
    return true;
  };
  await context.route('https://www.youtube.com/watch?*', route => route.fulfill({contentType: 'text/html', body: playerPage}));
  await context.route('https://www.youtube.com/test-clip/*', route => {
    const film = new URL(route.request().url()).pathname.split('/').pop();
    return route.fulfill({contentType: 'audio/wav', body: clips[film]});
  });
  async function open(film) {
    const tab = await context.newPage();
    await tab.setViewportSize({width: 960, height: 650});
    await tab.goto('https://www.youtube.com/watch?v=' + film);
    await eventually(() => tab.locator('video').evaluate(v => v.readyState >= 2), 'Original media did not load');
    await tab.locator('#play-original').click();
    await eventually(() => tab.locator('video').evaluate(v => v.currentTime > 0), 'Original video did not play.');
    return tab;
  }
  const withAudio = callback => withExtensionDocument(context, base + 'offscreen.html', callback);
  if (measureSound) await measureDubOutput(context, base + 'offscreen.html');
  return {open, holdResponse, status, uncached, prepares, cancels, trackReads, withAudio, context};
}

export async function switchDub(tab) {
  const button = tab.locator('.voiceon-btn');
  if (await button.getAttribute('aria-expanded') !== 'true') await button.click();
  await tab.locator('#voiceon-panel [data-act=switch]').click();
}

export async function expectTrack(read, film) {
  const duration = durations[film];
  // The three files have distinct durations, so decoding the previous film cannot satisfy this check.
  await eventually(() => read(`!dubAudio.paused && dubAudio.duration === ${duration} && dubAudio.currentTime > 0`),
    'The audible translation must belong to ' + film);
}

export async function expectStopped(read) {
  await eventually(() => read('dubAudio.paused || dubAudio.ended'),
    'The unwanted translation is still playing.');
}

// Install before playback to observe any mixing nodes added by the extension.
export async function measureDubOutput(context, offscreenURL) {
  await context.serviceWorkers()[0].evaluate(async () => {
    if (!(await chrome.runtime.getContexts({contextTypes: ['OFFSCREEN_DOCUMENT']})).length) {
      await chrome.offscreen.createDocument({
        url: 'offscreen.html', reasons: ['AUDIO_PLAYBACK'], justification: 'Measure the translated test signal',
      });
    }
  });
  await withExtensionDocument(context, offscreenURL, read => read('(' + installLevelProbe.toString() + ')()'));
}

// Runs in the player's document. A tap on a final Web Audio node observes gain-based mixing without
// changing the signal path. For a directly rendered element, captureStream supplies the decoded
// samples before the native element's volume/mute stage, so apply that stage to the measurement.
function installLevelProbe() {
  const outputs = new Map();
  const connect = AudioNode.prototype.connect;
  AudioNode.prototype.connect = function (target, ...args) {
    const result = connect.call(this, target, ...args);
    if (target === this.context.destination && !outputs.has(this)) {
      const analyser = this.context.createAnalyser();
      connect.call(this, analyser);
      outputs.set(this, analyser);
    }
    return result;
  };
  const rms = analyser => {
    const samples = new Float32Array(analyser.fftSize);
    analyser.getFloatTimeDomainData(samples);
    return Math.sqrt(samples.reduce((sum, x) => sum + x * x, 0) / samples.length);
  };
  let direct;
  window.translationLevel = () => {
    if (outputs.size) return Math.max(...Array.from(outputs.values(), rms));
    if (dubAudio.paused || dubAudio.muted) return 0;
    if (!direct) {
      const ctx = new AudioContext();
      direct = ctx.createAnalyser();
      ctx.createMediaStreamSource(dubAudio.captureStream()).connect(direct);
      ctx.resume();
    }
    return rms(direct) * dubAudio.volume;
  };
}
