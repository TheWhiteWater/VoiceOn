// Real extension pages and content scripts in Chromium. The fixture supplies a local API and a YouTube player shell.
import assert from 'node:assert/strict';
import test from 'node:test';
import { eventually, launchVoiceOn, openPlayerMenu, withNativePopup } from './ui-browser.mjs';

async function tabTo(page, control, backwards = false) {
  const key = backwards ? 'Shift+Tab' : 'Tab';
  for (let step = 0; step < 24; step++) {
    if (await control.evaluate(el => el === document.activeElement)) return;
    await page.keyboard.press(key);
  }
  assert.fail('Keyboard navigation did not reach ' + await control.innerText());
}

for (const [product, heading, setting, back] of [
  ['page-reader', 'Reading', 'English voice', 'Back to the reader'],
  ['voiceon', 'Video', 'Translation mode', 'Back to VoiceOn'],
]) {
  test('P01 keyboard navigation opens and leaves settings in ' + product, async t => {
    const {popup} = await launchVoiceOn(t, {product});
    const page = await popup();
    const settings = page.getByRole('link', {name: 'Settings', exact: true});
    await tabTo(page, settings);
    await page.keyboard.press('Enter');
    await page.getByRole('combobox', {name: setting, exact: true}).waitFor();
    assert.ok(await page.getByRole('heading', {name: heading, exact: true}).evaluate(el => el === document.activeElement));
    await tabTo(page, page.getByRole('link', {name: back}), true);
    await page.keyboard.press('Enter');
    await settings.waitFor();
    assert.ok(await settings.evaluate(el => el === document.activeElement));
  });
}

test('P02 closing an unsaved provider draft leaves the active service intact and discards the typed key', async t => {
  const {api, videoSettings} = await launchVoiceOn(t);
  const page = await videoSettings();
  const original = await page.locator('#tr-kind').inputValue();
  await page.locator('#tr-url').fill('https://example.invalid/v1');
  await page.locator('#tr-model').fill('draft-model');
  await page.locator('#tr-key').fill('fixture-only');
  await page.close();
  const next = await videoSettings();
  assert.equal(await next.locator('#tr-kind').inputValue(), original);
  assert.equal(await next.locator('#tr-model').inputValue(), api.translator.model);
  assert.equal(await next.locator('#tr-key').inputValue(), '');
  assert.deepEqual(api.writes, []);
});

test('P03 a user retries a rejected cache change and finds the accepted limit after reopening', async t => {
  const {api, videoSettings} = await launchVoiceOn(t);
  const page = await videoSettings();
  const limit = page.getByRole('combobox', {name: 'Storage limit'});
  const saved = await limit.inputValue();
  api.rejectWrites = true;
  await limit.selectOption('10');
  const error = page.getByRole('alert').filter({hasText: /save/i});
  await error.waitFor();
  assert.equal(await limit.inputValue(), saved);
  api.rejectWrites = false;
  await limit.selectOption('10');
  await eventually(() => api.cache.limit_gb === 10, 'The repeat request was not accepted');
  await error.waitFor({state:'hidden'});
  await page.close();
  assert.equal(await (await videoSettings()).getByRole('combobox', {name: 'Storage limit'}).inputValue(), '10');
  assert.equal(api.writes.filter(write => write.dub_cache_gb === 10).length, 2);
});

test('P04 a second video remembers the target language and hidden subtitles without starting a dub', async t => {
  const {api, context} = await launchVoiceOn(t);
  const tab = await openPlayerMenu(context);
  const panel = tab.getByRole('dialog');
  const language = panel.getByRole('button', {name: /Translate to/});
  const captions = panel.getByRole('switch', {name: 'Translated captions'});
  await captions.press('Space');
  await eventually(async () => await captions.getAttribute('aria-checked') === 'false', 'Captions did not turn off');
  await language.press('Enter');
  await panel.getByRole('menuitemradio', {name:'English'}).press('Enter');
  await language.filter({hasText:'English'}).waitFor();
  await tab.goto('https://www.youtube.com/watch?v=secondFixture');
  await tab.locator('.voiceon-btn').click();
  await language.filter({hasText:'English'}).waitFor();
  assert.equal(await captions.getAttribute('aria-checked'), 'false');
  assert.equal(await panel.getByRole('switch', {name: 'Voice-over', exact: true}).getAttribute('aria-checked'), 'false');
  assert.deepEqual(api.prepares, []);
});

test('P05 an unavailable video voice exposes the failure to a listener navigating by keyboard', async t => {
  const {api, context} = await launchVoiceOn(t);
  api.dubResults = [{detail:'OmniVoice requires a GPU'}];
  const tab = await openPlayerMenu(context);
  const panel = tab.getByRole('dialog');
  const toggle = panel.getByRole('switch', {name: 'Voice-over', exact: true});
  await toggle.press('Space');
  const retry = panel.getByRole('button', {name:/Retry voice-over/});
  await retry.waitFor();
  assert.match(await panel.innerText(), /OmniVoice/i);
  // Accept an announced message, a focused explanation, or an explanation linked to the focused control.
  const accessibleFeedback = await tab.evaluate(() => {
    const reason = /OmniVoice|GPU|CUDA|графическ[а-яё]* процессор/i;
    const focused = document.activeElement;
    const live = [...document.querySelectorAll('[role=alert], [role=status], [aria-live=assertive], [aria-live=polite]')]
      .filter(el => el.checkVisibility() && !el.closest('[aria-hidden=true], [aria-live=off]'));
    const descriptions = ['aria-describedby', 'aria-errormessage', 'aria-labelledby']
      .flatMap(key => (focused.getAttribute(key) || '').split(/\s+/).filter(Boolean))
      .map(id => document.getElementById(id)?.textContent);
    return [...live.map(el => el.innerText), ...descriptions, focused.getAttribute('aria-label'),
      focused !== document.body ? focused.innerText : ''].some(text => reason.test(text || ''));
  });
  assert.ok(accessibleFeedback, 'The error is visible, but its cause is neither announced nor available on the focused control');
});

test('P06 Escape can dismiss the video menu after tabbing past its last control', async t => {
  const {context} = await launchVoiceOn(t);
  const tab = await openPlayerMenu(context);
  const panel = tab.getByRole('dialog');
  await tab.evaluate(() => {
    const link = document.createElement('a');
    link.href = '#next';
    link.textContent = 'Next section';
    document.body.append(link);
  });
  await tabTo(tab, panel.getByRole('button', {name:'Translator and storage'}));
  await tab.keyboard.press('Tab');
  await tab.keyboard.press('Escape');
  assert.equal(await panel.isVisible(), false, 'The menu stayed over the video after Tab and Escape');
  assert.equal(await tab.locator('.voiceon-btn').getAttribute('aria-expanded'), 'false');
});

for (const [id, width] of [['P07', 800], ['P08', 640]]) {
  test(`${id} the playback switch is clickable at 200% zoom with a window width of ${width}px`, async t => {
    const {api, context} = await launchVoiceOn(t);
    api.dubResults = [{state:'voicing', done:0, total:2}];
    const tab = await openPlayerMenu(context);
    await tab.keyboard.press('Escape');
    await tab.locator('#movie_player').evaluate(player => {
      Object.assign(player.style, {height:'auto', aspectRatio:'16/9', overflow:'hidden'});
    });
    await tab.setViewportSize({width, height:900});
    const url = tab.url();
    await context.serviceWorkers()[0].evaluate(async url => {
      const [tab] = await chrome.tabs.query({url});
      await chrome.tabs.setZoom(tab.id, 2);
    }, url);
    await tab.waitForFunction(cssWidth => innerWidth === cssWidth, width / 2);
    await tab.locator('.voiceon-btn').click();
    const toggle = tab.getByRole('switch', {name:'Voice-over', exact:true});
    const point = await toggle.evaluate(el => {
      const r = el.getBoundingClientRect();
      const x = r.x + r.width/2, y = r.y + r.height/2;
      return {x, y, clickable:el.contains(document.elementFromPoint(x, y))};
    });
    assert.ok(point.clickable, 'The player clips the center of the dubbing switch at (' + point.x + ', ' + point.y + ')');
    await tab.mouse.click(point.x, point.y);
    await eventually(() => api.prepares.length === 1, 'Clicking the switch did not start preparation');
  });
}

for (const [kind, error] of [
  ['chatgpt', {chatgpt_error:true, chatgpt_reason:'limit'}],
  ['local', {translation_reason:'local_unreachable'}],
  ['claude', {translation_reason:'invalid_script'}],
]) test(kind + ' translation failure opens settings and lets the viewer retry', async t => {
  const {api, context, base} = await launchVoiceOn(t, {isPublic:'store'});
  api.translator.kind = kind;
  api.dubResults = [{state:'error', ...error, translation_error:true},
    {state:'translating'}];
  const tab = await openPlayerMenu(context);
  const menu = tab.getByRole('dialog');
  await menu.getByRole('switch', {name:'Voice-over', exact:true}).click();
  await menu.getByRole('button', {name:'Choose another translator'}).waitFor();
  await tab.keyboard.press('Escape');
  await tab.locator('#voiceon-note').getByRole('button', {name:'Choose another translator'}).click();
  await withNativePopup(context, base, async read => {
    await eventually(() => read("location.hash === '#settings' && document.activeElement?.id === 'tr-kind'"),
      'The action should open and focus translator selection');
  });
  assert.equal(api.prepares.length, 1);
  assert.equal(api.writes.length, 0);
  await tab.bringToFront();
  await tab.locator('.voiceon-btn').click();
  await menu.getByRole('button', {name:'Retry translation'}).click();
  await eventually(() => api.prepares.length === 2, 'The viewer can restart the stopped job');
  await tab.locator('#voiceon-note button').waitFor({state:'detached'});
});
