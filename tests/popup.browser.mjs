// Run with Node 20+, Playwright and its Chromium installed:
//   node --test tests/popup.browser.mjs
// CHROMIUM_EXECUTABLE can point at another extension-capable Chromium build.
import assert from 'node:assert/strict';
import test from 'node:test';
import { eventually, launchVoiceOn, openPlayerMenu, checkSettingsAndToolbar, sampleWav, withExtensionDocument, withNativePopup } from './ui-browser.mjs';

test('fresh Linux Chromium registers the documented keyboard shortcuts', {skip: process.platform !== 'linux'}, async t => {
  const {context} = await launchVoiceOn(t);
  const commands = await context.serviceWorkers()[0].evaluate(() => chrome.commands.getAll());
  assert.deepEqual(Object.fromEntries(commands.map(c => [c.name, c.shortcut])), {
    _execute_action: 'Alt+Shift+V',
    toggle: 'Alt+Shift+L',
    'read-selection': 'Alt+Shift+S',
  });
});

test('a local model saved with Enter survives reopening the popup', async t => {
  const {api, videoSettings} = await launchVoiceOn(t);
  const page = await videoSettings();
  await page.locator('#tr-model').fill('chosen-model');
  await page.locator('#tr-save').press('Enter');
  await eventually(() => api.translator.model === 'chosen-model', 'Enter did not save the model');
  await page.close();
  assert.equal(await (await videoSettings()).locator('#tr-model').inputValue(), 'chosen-model');
});

test('cloud selection discloses its recipient before saving, then confirms the choice', async t => {
  const {api, videoSettings} = await launchVoiceOn(t);
  const page = await videoSettings();
  await page.locator('#tr-kind').selectOption('claude');
  await eventually(async () => {
    assert.equal(api.writes.length, 0, 'Changing the selection persisted Claude before confirmation');
    return (await page.locator('body').innerText()).includes('Anthropic');
  }, 'No visible disclosure that Anthropic will receive captions');
  await page.locator('#tr-save').click();
  await eventually(() => api.translator.kind === 'claude', 'Confirmed provider was not saved');
});

test('settings become available after the offline server recovers in the same popup', async t => {
  const {api, videoSettings} = await launchVoiceOn(t, { online: false });
  const page = await videoSettings();
  assert.equal(await page.locator('#tr-kind').isVisible(), false);
  api.online = true;
  await page.locator('#server').click();
  await page.locator('body[data-server="ok"]').waitFor();
  await eventually(async () => await page.locator('#tr-kind').isVisible() &&
    await page.locator('#cache-gb').isVisible(), 'Server recovered but translator and cache are missing');
});

test('Space activates the focused Save control and leaves playback alone', async t => {
  const {api, videoSettings} = await launchVoiceOn(t);
  const page = await videoSettings();
  await page.evaluate(() => {
    window.playClicks = 0;
    document.querySelector('#play').addEventListener('click', () => window.playClicks++);
  });
  await page.locator('#tr-model').fill('keyboard-model');
  await page.locator('#tr-save').press('Space');
  assert.equal(await page.evaluate(() => window.playClicks), 0, 'Space started reading');
  await eventually(() => api.translator.model === 'keyboard-model', 'Space did not save the focused form');
});

test('an accepted cache limit is restored from the server', async t => {
  const {api, videoSettings} = await launchVoiceOn(t);
  const page = await videoSettings();
  await page.locator('#cache-gb').selectOption('20');
  await eventually(() => api.cache.limit_gb === 20, 'Cache limit was not sent');
  await page.close();
  assert.equal(await (await videoSettings()).locator('#cache-gb').inputValue(), '20');
});

test('a rejected cache limit restores the last saved value and displays an error', async t => {
  const {api, videoSettings} = await launchVoiceOn(t);
  const page = await videoSettings();
  const select = page.locator('#cache-gb');
  const lastSaved = await select.inputValue();
  const linesBefore = new Set((await page.locator('body').innerText()).split('\n'));
  api.rejectWrites = true;
  await select.selectOption('20');
  await eventually(() => api.writes.some(w => w.dub_cache_gb === 20), 'No cache update attempted');
  await eventually(async () => await select.inputValue() === lastSaved &&
    ((await page.locator('[role="alert"]:visible').allInnerTexts()).some(text => text.trim()) ||
      (await page.locator('body').innerText()).split('\n').some(line => line.trim() && !linesBefore.has(line))),
    'The rejected limit must be reverted and a visible save error shown');
});

test('player settings open on translator and cache; reopening the toolbar restores the reader', async t => {
  const {api, context, base} = await launchVoiceOn(t);
  const tab = await openPlayerMenu(context);
  const tooltip = await tab.locator('.voiceon-btn').getAttribute('aria-label');
  assert.match(tooltip, /cloud/i);
  assert.doesNotMatch(tooltip, /everything stays on this computer/i);
  await tab.locator('#voiceon-panel button[data-act=settings]').click();
  await eventually(() => api.configReads > 0, 'The settings window did not load its API configuration');
  await checkSettingsAndToolbar(context, base);
});

test('offline setup instructions can be followed outside the developer workspace', async t => {
  const {popup, base} = await launchVoiceOn(t, { online: false });
  const page = await popup();
  assert.equal(await page.locator('#host-install').textContent(), 'sh native/install.sh ' + new URL(base).hostname);
  const instructions = page.locator('#notice');
  assert.ok(await instructions.locator('#start').isEnabled(), 'Offer a way to start the server');
  await instructions.locator('summary').click();
  assert.match(await instructions.innerText(), /sh install\.sh/);
  assert.match(await instructions.innerText(), /\.venv\/bin\/python server\.py/);
  assert.doesNotMatch(await instructions.innerText(), /Workspace\/BrainOps|\.venvs\/mv-voice|\/home\/ali\//i,
    'Setup instructions must work in the reader’s own installation');
});

test('configured URL and model fields keep visible labels when filled', async t => {
  const {videoSettings} = await launchVoiceOn(t);
  const page = await videoSettings();
  const missing = [];
  for (const selector of ['#tr-url', '#tr-model']) {
    const field = page.locator(selector);
    assert.ok(await field.inputValue(), 'Use populated fields so placeholders are not visible');
    const labelled = await field.evaluate(input => {
      const ids = (input.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean);
      const labels = [...input.labels, ...ids.map(id => document.getElementById(id))];
      return labels.some(label => label?.checkVisibility() && label.innerText.trim());
    });
    if (!labelled) missing.push(selector);
  }
  assert.deepEqual(missing, [], 'Give each populated setting a visible label');
});

test('changing API origin clears a typed key and discloses where captions go', async t => {
  const {api, videoSettings} = await launchVoiceOn(t);
  api.translator = {kind: 'openai', base_url: 'https://first.invalid/v1', model: 'sample', has_key: true};
  const page = await videoSettings(), url = page.locator('#tr-url'), key = page.locator('#tr-key');
  await key.fill('test-only');
  await url.fill('https://first.invalid/v2');
  assert.equal(await key.inputValue(), 'test-only');
  await url.fill('https://second.invalid/v1');
  assert.equal(await key.inputValue(), '');
  assert.match(await page.locator('#tr-hint').innerText(), /second\.invalid/);
  assert.match(await page.locator('#tr-hint').innerText(), /removes the saved key/i);
  await page.locator('#tr-kind').selectOption('local');
  await url.fill('http://10.5.5.2:9000/v1');
  assert.match(await page.locator('#tr-hint').innerText(), /10\.5\.5\.2:9000/);
  await url.fill('http://[::1]:9000/v1');
  assert.match(await page.locator('#tr-hint').innerText(), /on this computer/);
  assert.deepEqual(api.writes, []);
});

test('a failed provider save keeps the draft for retry and clears the key after success', async t => {
  const {api, videoSettings} = await launchVoiceOn(t);
  const page = await videoSettings(), key = page.locator('#tr-key'), save = page.locator('#tr-save');
  await page.locator('#tr-kind').selectOption('openai');
  await key.fill('test-only');
  api.rejectWrites = true;
  await save.click();
  await eventually(async () => api.writes.length === 1 && await save.isEnabled(), 'Rejected save did not finish');
  assert.ok((await page.locator('#tr-status').innerText()).trim());
  assert.equal(api.translator.kind, 'local');
  assert.equal(await key.inputValue(), 'test-only');
  api.rejectWrites = false;
  await save.click();
  await eventually(async () => api.translator.kind === 'openai' && (await key.inputValue()) === '', 'Retry failed');
  assert.equal(api.writes.length, 2);
});

test('a server restart reloads the active configuration in an already open popup', async t => {
  const {api, videoSettings} = await launchVoiceOn(t);
  const page = await videoSettings();
  api.online = false;
  await page.locator('#server').click();
  await page.locator('#notice').waitFor();
  api.translator.model = 'after-restart';
  api.online = true;
  await page.locator('#server').click();
  await eventually(async () => (await page.locator('#tr-model').inputValue()) === 'after-restart',
    'The old configuration survived a reconnect');
});

test('reading controls and per-language preferences have separate views with working back navigation', async t => {
  const {context, popup} = await launchVoiceOn(t);
  const page = await popup();
  for (const selector of ['#play', '#read-selection', '#rate', '#volume', '#open-settings']) {
    assert.ok(await page.locator(selector).isVisible(), selector);
  }
  for (const selector of ['#voice-ru', '#voice-en', '#tr-kind', '#cache-gb']) {
    assert.equal(await page.locator(selector).isVisible(), false, selector);
  }
  await page.locator('#open-settings').click();
  await page.locator('#voice-en').waitFor();
  assert.equal(await page.locator('#play').isVisible(), false);
  assert.equal(await page.locator('#tr-kind').isVisible(), false);
  await page.locator('#reading-language').selectOption('en');
  await page.locator('#voice-ru').selectOption('baya');
  await page.locator('#voice-en').selectOption('en_1');
  for (const [lang, key] of [['ru', 'ArrowRight'], ['en', 'ArrowLeft']]) {
    // Native keyboard input dispatches both the input and change events.
    await page.locator('#rate-' + lang).press(key);
  }
  const ruRate = Number(await page.locator('#rate-ru').inputValue());
  const enRate = Number(await page.locator('#rate-en').inputValue());
  assert.ok(ruRate > 1 && enRate < 1, 'Each language must keep its own rate');
  const worker = context.serviceWorkers()[0];
  await eventually(async () => {
    const {lang, rates, voices} = await worker.evaluate(() => chrome.storage.local.get(['lang', 'rates', 'voices']));
    return lang === 'en' && rates?.ru === ruRate && rates.en === enRate && voices?.ru === 'baya' && voices.en === 'en_1';
  }, 'The independent language choices did not reach storage');
  await page.locator('#video-settings').click();
  await page.locator('#tr-kind').waitFor();
  assert.ok(await page.locator('#cache-gb').isVisible());
  assert.equal(await page.locator('#voice-ru').isVisible(), false);
  await page.locator('#back-to-reader').click();
  await page.locator('#play').waitFor();
  assert.equal(Number(await page.locator('#rate').inputValue()), enRate, 'The reader applies the selected English rate');
  await page.close();
  const reopened = await popup();
  await reopened.locator('#open-settings').click();
  await reopened.locator('#reading-language').waitFor();
  for (const [selector, value] of [['#reading-language','en'], ['#voice-ru','baya'], ['#voice-en','en_1'],
                                   ['#rate-ru',String(ruRate)], ['#rate-en',String(enRate)]]) {
    assert.equal(await reopened.locator(selector).inputValue(), value, selector);
  }
});

test('offline and model-loading states never offer an unusable reading action', async t => {
  const {api, popup} = await launchVoiceOn(t, { online: false });
  const page = await popup();
  const start = page.locator('#start');
  await start.waitFor();
  assert.ok(await start.isEnabled());
  for (const selector of ['#play', '#read-selection', '#rate', '#volume']) {
    assert.equal(await page.locator(selector).isVisible(), false, selector);
  }
  api.ready = false;
  api.online = true;
  await page.locator('#server').click();
  await page.locator('body[data-server="loading"]').waitFor();
  assert.equal(await page.locator('#play').isVisible(), false);
  assert.ok(!(await start.isVisible()) || !(await start.isEnabled()));
  api.ready = true;
  await page.locator('#server').click();
  await page.locator('#play').waitFor();
  assert.ok(await page.locator('#play').isEnabled());
  assert.equal(await start.isVisible(), false);
});

test('Read selection in the native toolbar reads only the selected article text', async t => {
  const {api, context, base} = await launchVoiceOn(t);
  const url = 'http://127.0.0.1:3610/selection-article';
  await context.route(url, route => route.fulfill({contentType:'text/html',
    body: '<html lang="en"><article><p id="sample">The selected sentence.</p><p>The rest of the page.</p></article></html>'}));
  const article = await context.newPage();
  await article.goto(url);
  await article.bringToFront();
  await article.locator('#sample').evaluate(node => {
    const range = document.createRange();
    range.selectNodeContents(node);
    const selection = getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
  });
  await context.serviceWorkers()[0].evaluate(() => chrome.action.openPopup());
  await withNativePopup(context, base, async evaluate => {
    await eventually(() => evaluate(`document.body?.dataset.server === 'ok' &&
      document.querySelector('#read-selection')?.getBoundingClientRect().height > 0`), 'Selection action is unavailable');
    await evaluate("document.querySelector('#read-selection').click()");
    await eventually(() => api.reads.length > 0, 'The selected article text was not requested');
    assert.deepEqual(api.reads.map(request => request.paragraphs), [['The selected sentence.']]);
    await eventually(() => evaluate(`document.body.dataset.status === 'error' &&
      document.querySelector('#error')?.innerText.includes('Test voice unavailable')`),
      'The reader must show the response of the voice service');
  });
});

test('loss of the server during playback keeps Pause usable without offering a new reading', async t => {
  const {api, context, base} = await launchVoiceOn(t);
  api.audio = sampleWav(12);
  const url = 'http://127.0.0.1:3610/reading-article';
  await context.route(url, route => route.fulfill({contentType:'text/html',
    body: '<title>Park trees</title><article><p>The old trees have grown in the town park for many years.</p></article>'}));
  const article = await context.newPage();
  await article.goto(url);
  await article.bringToFront();
  await context.serviceWorkers()[0].evaluate(() => chrome.action.openPopup());
  await withNativePopup(context, base, async evaluate => {
    await eventually(() => evaluate("document.body?.dataset.server === 'ok' && !document.querySelector('#play')?.disabled"),
      'Read page is unavailable');
    await evaluate("document.querySelector('#play').click()");
    await eventually(() => evaluate("document.body.dataset.status === 'playing'"), 'The audio did not start playing');
    api.online = false;
    await evaluate("document.querySelector('#server').click()");
    await eventually(() => evaluate("document.body.dataset.server === 'down'"), 'Disconnect was not detected');
    assert.ok(await evaluate(`document.querySelector('#play').getBoundingClientRect().height > 0 &&
      !document.querySelector('#play').disabled && document.querySelector('#play').textContent.includes('Pause')`),
      'The playing paragraph must still have a working Pause button');
    assert.ok(await evaluate(`!document.querySelector('#read-selection').getBoundingClientRect().height &&
      !document.querySelector('#here').getBoundingClientRect().height`));
    await evaluate("document.querySelector('#play').click()");
    await eventually(() => evaluate("document.body.dataset.status === 'paused'"),
      'The offline reader did not pause the buffered paragraph');
    await withExtensionDocument(context, base + 'offscreen.html', async player => {
      assert.ok(await player('audio.paused && !audio.ended && audio.duration > 0'),
        'The actual buffered audio must pause before its end');
    });
    assert.equal(api.reads.length, 1, 'Pausing must not start another reading');
  });
});

for (const outcome of ['partial', 'error', 'unavailable']) {
  test(`player outcome ${outcome} is explained and retries only on request`, async t => {
    const {api, context} = await launchVoiceOn(t);
    api.dubResults = [outcome === 'unavailable' ? {detail: 'OmniVoice requires a GPU'} :
      {state: outcome, voice_failure: outcome, done: outcome === 'partial' ? 3 : 0, total: 5},
      {state: 'voicing', done: 0, total: 5}];
    const tab = await openPlayerMenu(context);
    const panel = tab.locator('#voiceon-panel'), toggle = panel.locator('[data-act=switch]');
    await toggle.click();
    const status = panel.locator('.status');
    const message = {partial: '3 of 5', error: 'Could not generate', unavailable: 'OmniVoice'};
    await status.filter({hasText: message[outcome]}).waitFor();
    assert.equal(await toggle.getAttribute('aria-checked'), 'true');
    const retry = panel.locator('[data-act=retry]');
    if (outcome === 'partial') {
      // A status refresh while the volume slider has focus must update in place.
      await panel.locator('input[type=range]').first().focus();
      api.dubResults[0].done = 4;
      await status.filter({hasText: '4 of 5'}).waitFor();
    }
    assert.equal(await retry.count(), 1);
    assert.equal(api.prepares.length, 1);
    assert.equal(api.prepares[0].retry, undefined);
    await retry.click();
    await eventually(() => api.prepares.length === 2, 'One explicit retry must reach the server');
    assert.equal(api.prepares[1].retry, true);
    await retry.waitFor({state: 'hidden'});
    await toggle.click();
    await eventually(async () => (await toggle.getAttribute('aria-checked')) === 'false',
      'The player must return control over the original soundtrack');
  });
}
