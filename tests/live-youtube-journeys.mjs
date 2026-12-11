// Optional network checks: node --test tests/live-youtube-journeys.mjs
// Only YouTube's watch page and original media use the network. VoiceOn always gets a local test tone.
import assert from 'node:assert/strict';
import {once} from 'node:events';
import {createServer} from 'node:http';
import {createRequire} from 'node:module';
import {connect} from 'node:net';
import test from 'node:test';
import {fileURLToPath} from 'node:url';
import {eventually, sampleWav, withExtensionDocument} from './ui-browser.mjs';

import {measureDubOutput} from './video-journey-fixture.mjs';

const {chromium} = createRequire(import.meta.url)('playwright');
const extension = fileURLToPath(new URL('../extension/', import.meta.url));
const filmA = 'Sj9OfSwJMPE', filmB = 'aircAruvnKk';
const duration = 40;
const tone = sampleWav(duration);
const googleHosts = ['youtube.com', 'youtube-nocookie.com', 'googlevideo.com', 'ytimg.com', 'ggpht.com',
  'googleusercontent.com', 'gstatic.com', 'google.com', 'googleapis.com', 'doubleclick.net', 'googlesyndication.com'];

async function launchWithFakeDub(t) {
  const prepares = [];
  const ready = {state:'ready', done:1, total:1, edges:[0, duration], ready:[0], whole:true};
  const proxy = createServer(async (req, res) => {
    const url = new URL(req.url, 'http://unused.invalid');
    const json = (status, value) => {
      res.writeHead(status, {'Content-Type':'application/json', 'Cache-Control':'no-store'});
      res.end(JSON.stringify(value));
    };
    if (url.origin !== 'http://127.0.0.1:3610') return json(403, {});
    if (url.pathname === '/health') return json(200, {ready:true, langs:['ru','en'], voices:{ru:['xenia'], en:['en_1']}, default_voices:{ru:'xenia', en:'en_1'}});
    if (url.pathname === '/dub/prepare') {
      let body = '';
      for await (const chunk of req) body += chunk;
      const request = JSON.parse(body);
      prepares.push({video:request.video, check:request.check});
      return json(200, {job:'fixture-' + request.video, ...ready});
    }
    if (url.pathname === '/dub/status') return json(200, {job:url.searchParams.get('job'), ...ready});
    if (url.pathname === '/dub/manifest') return json(200, {phrases:[{start:0, duration, text:'Test tone'}]});
    if (url.pathname === '/dub/track') {
      res.writeHead(200, {'Content-Type':'audio/wav'});
      return res.end(tone);
    }
    if (['/dub/position', '/dub/cancel', '/log'].includes(url.pathname)) return json(200, {});
    return json(404, {});
  });
  // Chromium's extension worker also uses this proxy. No loopback bypass or provider traffic.
  proxy.on('connect', (req, socket, head) => {
    const {hostname, port} = new URL('https://' + req.url);
    if ((port && port !== '443') || !googleHosts.some(h => hostname === h || hostname.endsWith('.' + h))) {
      socket.destroy();
      return;
    }
    const upstream = connect(443, hostname, () => {
      socket.write('HTTP/1.1 200 Connection Established\r\n\r\n');
      if (head.length) upstream.write(head);
      socket.pipe(upstream).pipe(socket);
    });
    upstream.on('error', () => socket.destroy());
    socket.on('error', () => upstream.destroy());
    socket.on('close', () => upstream.destroy());
  });
  proxy.listen(0, '127.0.0.1');
  await once(proxy, 'listening');
  let context;
  t.after(async () => {
    try { await context?.close(); }
    finally { await new Promise(resolve => proxy.close(resolve)); }
  });
  context = await chromium.launchPersistentContext('', {
    channel:'chromium', executablePath:process.env.CHROMIUM_EXECUTABLE || undefined, headless:true,
    viewport:{width:1280, height:800}, locale:'en-NZ',
    proxy:{server:'http://127.0.0.1:' + proxy.address().port, bypass:'<-loopback>'},
    args:['--load-extension=' + extension, '--disable-extensions-except=' + extension, '--mute-audio'],
  });
  context.setDefaultTimeout(5000);
  const worker = context.serviceWorkers()[0] || await context.waitForEvent('serviceworker');
  return {page:context.pages()[0], context, offscreen:new URL('offscreen.html', worker.url()).href, prepares};
}

// Only native page and original-media failures are external. A missing VoiceOn control/track is a test failure.
async function openPublicFilm(t, page, film, requirePlayback) {
  const url = 'https://www.youtube.com/watch?v=' + film;
  try {
    const response = await page.goto(url, {waitUntil:'domcontentloaded', timeout:30000});
    if (!response?.ok()) throw new Error('watch page HTTP ' + response?.status());
    await page.waitForFunction(id => {
      const player = document.getElementById('movie_player');
      return player?.getPlayerResponse?.()?.videoDetails?.videoId === id &&
        document.querySelector('ytd-watch-flexy:not([hidden])')?.getAttribute('video-id') === id;
    }, film, {timeout:15000});
    if (requirePlayback) {
      const video = page.locator('#movie_player video.html5-main-video');
      if (await video.evaluate(v => v.paused)) {
        await page.locator('#movie_player').hover();
        await page.locator('#movie_player .ytp-play-button').click();
      }
      await page.waitForFunction(() => {
        const video = document.querySelector('#movie_player video.html5-main-video');
        return video && !video.paused && video.currentTime > 0.2 && !video.closest('.ad-showing');
      }, undefined, {timeout:16000});
    }
    t.diagnostic('Loaded ' + url);
    return true;
  } catch (error) {
    const reason = await page.evaluate(() => {
      const player = document.getElementById('movie_player');
      return player?.getPlayerResponse?.()?.playabilityStatus?.reason ||
        player?.querySelector('.ytp-error-content-wrap')?.innerText || document.title;
    }).catch(() => '');
    t.skip('Live YouTube player unavailable for ' + film + ': ' + reason + ' (' + error.message.split('\n')[0] + ')');
    return false;
  }
}

async function openDubMenu(page) {
  const player = page.locator('#movie_player');
  await player.hover();
  const button = player.locator('.voiceon-btn');
  if (await button.getAttribute('aria-expanded') !== 'true') await button.click();
  const toggle = page.getByRole('dialog', {name:'VoiceOn voice-over'}).getByRole('switch', {name:'Voice-over', exact:true});
  await toggle.waitFor();
  return toggle;
}

async function withPlayingDub(t, check, {measureSound = false} = {}) {
  const {page, context, offscreen, prepares} = await launchWithFakeDub(t);
  if (!await openPublicFilm(t, page, filmA, true)) return;
  const toggle = await openDubMenu(page);
  assert.equal(await toggle.getAttribute('aria-checked'), 'false');
  if (measureSound) await measureDubOutput(context, offscreen);
  await toggle.click();
  await withExtensionDocument(context, offscreen, async read => {
    await eventually(() => read(`!dubAudio.paused && !dubAudio.muted && dubAudio.volume > 0 && dubAudio.duration === ${duration} && dubAudio.currentTime > 0`), 'VoiceOn did not start the test tone');
    const start = await read('dubAudio.currentTime');
    await eventually(() => read('dubAudio.currentTime > ' + (start + 0.25)), 'The test tone did not advance');
    t.diagnostic('Original film and synthetic dub are playing. Dub time ' + start.toFixed(2) + ' → ' + (await read('dubAudio.currentTime')).toFixed(2));
    await page.keyboard.press('Escape');
    await check({page, read, prepares});
  });
}

test('live V07 YouTube mute silences the dub and unmute restores it', async t => {
  await withPlayingDub(t, async ({page, read}) => {
    const player = page.locator('#movie_player'), video = player.locator('video.html5-main-video');
    const mute = player.locator('.ytp-mute-button');
    await eventually(() => read('translationLevel() > 0.02'), 'The translated test tone was silent before mute');
    await player.hover();
    if (await video.evaluate(v => v.muted)) await mute.click();
    await eventually(() => video.evaluate(v => !v.muted), 'YouTube did not unmute its original soundtrack');
    await mute.click();
    await eventually(() => video.evaluate(v => v.muted), 'The native YouTube mute control did not mute the original');
    await eventually(() => read('translationLevel() < 0.001'),
      'YouTube muted the original, but VoiceOn kept its track playing at nonzero volume');
    await mute.click();
    await eventually(() => video.evaluate(v => !v.muted), 'The original did not unmute');
    await eventually(() => read('translationLevel() > 0.02'),
      'VoiceOn did not resume the audible translation');
  }, {measureSound: true});
});

test('live V11 opening another watch URL in the same tab leaves its dub switched off', async t => {
  await withPlayingDub(t, async ({page, prepares}) => {
    if (!await openPublicFilm(t, page, filmB, false)) return;
    const toggle = await openDubMenu(page);
    await eventually(async () => await toggle.getAttribute('aria-checked') === 'false',
      'The new film shows dubbing enabled after replacing the previous watch page');
    assert.ok(!prepares.some(req => req.video === filmB && !req.check), 'VoiceOn prepared the new film without a request');
  });
});
