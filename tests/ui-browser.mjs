// A real unpacked extension and a fresh profile for each test. All browser traffic goes to this
// loopback proxy. It only serves VoiceOn's test API, never forwards requests. The tests do not invoke the native helper.
import { createServer } from 'node:http';
import { once } from 'node:events';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';

const { chromium } = createRequire(import.meta.url)('playwright');
import { productDirectory } from './built-products.mjs';

// A short local tone exercises the real media clock without a TTS model.
export function sampleWav(seconds = 1) {
  const rate = 8000, samples = Math.round(rate * seconds);
  const audio = Buffer.alloc(44 + samples + samples % 2);
  audio.write('RIFF', 0); audio.writeUInt32LE(audio.length - 8, 4); audio.write('WAVEfmt ', 8);
  audio.writeUInt32LE(16, 16); audio.writeUInt16LE(1, 20); audio.writeUInt16LE(1, 22);
  audio.writeUInt32LE(rate, 24); audio.writeUInt32LE(rate, 28);
  audio.writeUInt16LE(1, 32); audio.writeUInt16LE(8, 34);
  audio.write('data', 36); audio.writeUInt32LE(samples, 40);
  for (let i = 0; i < samples; i++) audio[44 + i] = 128 + Math.round(30 * Math.sin(2 * Math.PI * 220 * i / rate));
  return audio;
}

export async function eventually(read, reason) {
  const until = Date.now() + 5000;
  do {
    const result = await read();
    if (result) return result;
    await delay(40);
  } while (Date.now() < until);
  throw new Error(reason);
}

export async function launchVoiceOn(t, { online = true, locale = 'en-US', product = 'voiceon', isPublic = false } = {}) {
  const products = product === 'both' ? ['page-reader', 'voiceon'] : [product];
  const extension = products.map(p => fileURLToPath(productDirectory(p, isPublic))).join(',');
  const api = { online, ready: true, rejectWrites: false, writes: [], configReads: 0, prepares: [], dubResults: [], reads: [], failAudioIds: new Set(), translator: {
    kind: 'local', model: 'test-model', base_url: 'http://127.0.0.1:3620/v1', has_key: false,
  }, cache: { limit_gb: 5, used_bytes: 0 } };

  const proxy = createServer(async (request, response) => {
    const url = new URL(request.url, 'http://unused.invalid');
    const json = (code, value) => {
      response.writeHead(code, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' });
      response.end(JSON.stringify(value));
    };
    if (url.origin !== 'http://127.0.0.1:3610') return json(403, {});
    if (!api.online) return request.socket.destroy();
    if (url.pathname === '/health') return json(200, {
      ready: api.ready, dub_voices: api.dubVoices, langs: ['ru', 'en'], voices: {ru: ['xenia', 'baya'], en: ['en_0', 'en_1']},
      default_voices: {ru: 'xenia', en: 'en_0'},
    });
    let body = {};
    if (request.method === 'POST') {
      let data = '';
      for await (const chunk of request) data += chunk;
      if (data) body = JSON.parse(data);
    }
    if (api.handleRequest && await api.handleRequest({ url, body, request, response, json })) return;
    if (url.pathname === '/prefetch') {
      api.reads.push(body);
      if (api.audio) return json(200, {
        ids: body.paragraphs.map((_, i) => String(i)), langs: body.paragraphs.map(() => 'en'),
      });
      return json(503, {detail: 'Test voice unavailable'});
    }
    if (url.pathname.startsWith('/audio/') && api.audio) {
      if (api.failAudioIds.has(url.pathname.slice('/audio/'.length))) return json(503, {detail: 'Audio unavailable'});
      response.writeHead(200, {'Content-Type': 'audio/wav'});
      return response.end(api.audio);
    }
    // These UI tests consume job status; the fixture never runs synthesis.
    if (url.pathname === '/dub/prepare') {
      api.prepares.push(body);
      const job = String(api.prepares.length);
      const status = api.dubResults[Number(job) - 1];
      if (!status) return json(404, {});
      if (status.detail) return json(503, status);
      return json(200, {job, ...status});
    }
    if (url.pathname === '/dub/status') {
      const job = url.searchParams.get('job');
      return json(200, {job, ...api.dubResults[Number(job) - 1]});
    }
    if (url.pathname === '/dub/cancel') return json(200, {});
    if (url.pathname !== '/config') return json(404, {});
    if (request.method === 'POST') {
      api.writes.push(body);
      if (api.rejectWrites) return json(503, { detail: 'Could not save settings' });
      if (body.translator) Object.assign(api.translator, body.translator);
      for (const flag of ['youtube_captions','youtube_translate']) {
        if (typeof body[flag] === 'boolean') api[flag] = body[flag];
      }
      if (body.dub_steps) {
        api.dubSteps = body.dub_steps;
        api.fastDub = body.dub_steps !== 32;
      }
      if (typeof body.fast_dub === 'boolean') api.fastDub = body.fast_dub;
      if (body.dub_cache_gb) api.cache.limit_gb = body.dub_cache_gb;
    }
    if (request.method === 'GET') api.configReads++;
    json(200, { youtube_captions:api.youtube_captions, youtube_translate:api.youtube_translate,
      translator: api.translator, dub_cache: api.cache, fast_dub: api.fastDub ?? false, adaptive_supported: true, dub_steps: api.dubSteps ?? 32 });
  });
  proxy.on('connect', (_req, socket) => socket.destroy());
  proxy.listen(0, '127.0.0.1');
  await once(proxy, 'listening');
  let context;
  t.after(async () => {
    try { await context?.close(); }
    finally { await new Promise(resolve => proxy.close(resolve)); }
  });
  context = await chromium.launchPersistentContext('', {
    locale,
    channel: 'chromium', executablePath: process.env.CHROMIUM_EXECUTABLE || undefined,
    headless: true, viewport: { width: 320, height: 540 },
    proxy: { server: 'http://127.0.0.1:' + proxy.address().port, bypass: '<-loopback>' },
    args: ['--disable-extensions-except=' + extension, '--load-extension=' + extension],
  });
  context.setDefaultTimeout(5000);
  const workers = {};
  await eventually(async () => {
    for (const worker of context.serviceWorkers()) {
      const name = await worker.evaluate(() => chrome.runtime.getManifest().name);
      workers[name === 'Page Reader' ? 'page-reader' : 'voiceon'] = worker;
    }
    return products.every(p => workers[p]);
  }, 'The installed extension did not start its worker');
  const baseFor = p => new URL('.', workers[p].url()).href;
  const base = baseFor(products[0]);
  async function popup(p = products[0]) {
    const page = await context.newPage();
    await page.goto(baseFor(p) + 'popup.html');
    await page.locator(api.online ? 'body[data-server="ok"] #open-settings' : '#notice').waitFor();
    return page;
  }
  async function videoSettings() {
    const page = await popup();
    await page.locator('#open-settings').click();
    if (api.online) await page.locator('#tr-kind').waitFor();
    return page;
  }
  return { api, context, base, baseFor, workers, popup, videoSettings };
}

// Only the player shell is synthetic. Its menu, messages and toolbar popup belong to VoiceOn.
export async function openPlayerMenu(context) {
  await context.route('https://www.youtube.com/**', route => route.fulfill({
    contentType: 'text/html', body: '<div id="movie_player" style="position:relative;height:450px">' +
      '<video></video><div class="ytp-right-controls" style="position:absolute;bottom:0"></div></div>',
  }));
  const tab = await context.newPage();
  await tab.setViewportSize({width: 880, height: 560});
  await tab.goto('https://www.youtube.com/watch?v=testFixture');
  await tab.locator('.voiceon-btn').click();
  return tab;
}

// Native toolbar popups live outside Playwright's tab list. Inspect the actual window via CDP.
export async function withExtensionDocument(context, url, inspect) {
  const cdp = await context.browser().newBrowserCDPSession();
  let sessionId, id = 0;
  const replies = new Map();
  cdp.on('Target.receivedMessageFromTarget', event => {
    if (event.sessionId !== sessionId) return;
    const reply = JSON.parse(event.message);
    replies.set(reply.id, reply);
  });
  async function attach() {
    const target = await eventually(async () => {
      const {targetInfos} = await cdp.send('Target.getTargets');
      return targetInfos.find(t => t.url.split('#')[0] === url);
    }, 'The extension document did not open: ' + url);
    ({sessionId} = await cdp.send('Target.attachToTarget', {targetId: target.targetId}));
    return target.targetId;
  }
  async function evaluate(expression) {
    const message = JSON.stringify({id: ++id, method: 'Runtime.evaluate',
      params: {expression, returnByValue: true}});
    await cdp.send('Target.sendMessageToTarget', {sessionId, message});
    const reply = await eventually(() => replies.get(id), 'Popup inspection failed');
    return reply.result?.result?.value;
  }
  try {
    const targetId = await attach();
    return await inspect(evaluate, targetId);
  } finally {
    await cdp.detach();
  }
}

export function withNativePopup(context, base, inspect) {
  return withExtensionDocument(context, base + 'popup.html', inspect);
}

export async function withReaderPopup(context, base, inspect) {
  const worker = context.serviceWorkers().find(w => w.url().startsWith(base));
  await worker.evaluate(() => chrome.action.openPopup());
  let targetId;
  try {
    return await withNativePopup(context, base, async (evaluate, target) => {
      targetId = target;
      await eventually(() => evaluate("document.body?.dataset.server === 'ok'"), 'Reader did not connect');
      return inspect(evaluate, target);
    });
  } finally {
    if (targetId) await closePopup(context, targetId);
  }
}

async function closePopup(context, targetId) {
  const cdp = await context.browser().newBrowserCDPSession();
  try {
    await cdp.send('Target.closeTarget', { targetId });
    await eventually(async () => !(await cdp.send('Target.getTargets')).targetInfos.some(t => t.targetId === targetId),
      'Popup did not close');
  } finally {
    await cdp.detach();
  }
}

export async function checkSettingsAndToolbar(context, base) {
  const targetId = await withNativePopup(context, base, async (evaluate, target) => {
    const measure = () => evaluate(`(() => {
      const boxes = ['#tr-kind', '#cache-gb'].map(s => document.querySelector(s)?.getBoundingClientRect());
      return {loaded: boxes.every(b => b?.height > 0),
        inView: boxes.every(b => b?.height > 0 && b.top >= 0 && b.bottom <= innerHeight)};
    })()`);
    await eventually(async () => (await measure())?.loaded, 'Extension settings did not finish loading');
    await eventually(async () => (await measure())?.inView,
      'Loaded translator and cache controls must be in view when opened from the player settings command');
    return target;
  });
  await closePopup(context, targetId);
  await context.serviceWorkers()[0].evaluate(() => chrome.action.openPopup());
  await withNativePopup(context, base, async evaluate => {
    await eventually(() => evaluate(`document.body?.dataset.server === 'ok' && location.hash === '' && scrollY === 0 &&
      document.querySelector('#open-settings')?.getBoundingClientRect().height > 0 &&
      !document.querySelector('#play')?.getBoundingClientRect().height &&
      !document.querySelector('#tr-kind')?.getBoundingClientRect().height`),
      'The normal toolbar on YouTube must show the video view without article or translator controls');
  });
}
