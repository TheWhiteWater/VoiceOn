// The menu and its service worker run unmodified. The local fixture supplies a YouTube player shell.
import assert from 'node:assert/strict';
import test from 'node:test';
import {eventually, launchVoiceOn, openPlayerMenu} from './ui-browser.mjs';

test('a small player shows language, voice, captions, volume and the settings link without scrolling', async t => {
  const {context} = await launchVoiceOn(t);
  const tab = await openPlayerMenu(context);
  const panel = tab.getByRole('dialog');
  assert.equal(await panel.locator('button').first().getAttribute('data-act'), 'switch');
  assert.deepEqual(await panel.locator('button[data-page]').evaluateAll(buttons => buttons.map(b => b.dataset.page)),
    ['lang', 'voice', 'subtitles']);
  assert.equal(await panel.getByRole('slider').count(), 2);
  assert.equal(await panel.locator('[data-page=source], [data-act=copy]').count(), 0);
  assert.ok(await panel.evaluate(el => el.scrollHeight <= el.clientHeight),
    'At 450px video height the settings link should fit in the initial idle menu');

  const captions = panel.getByRole('switch', {name: 'Субтитры перевода'});
  assert.equal(await captions.getAttribute('aria-checked'), 'true');
  await captions.click();
  await eventually(async () => await captions.getAttribute('aria-checked') === 'false',
    'The main-screen switch should turn translated captions off');
  await panel.locator('[data-page=lang]').click();
  const english = panel.getByRole('menuitemradio', {name: 'English'});
  await english.click();
  await panel.locator('[data-page=lang]').filter({hasText: 'English'}).waitFor();
  assert.equal(await panel.locator('[data-page=lang]').evaluate(el => el === document.activeElement), true);
  await tab.keyboard.press('Escape');
  assert.equal(await panel.count(), 0);
  assert.equal(await tab.locator('.voiceon-btn').getAttribute('aria-expanded'), 'false');
});

test('source selection, back and Escape return to the correct level with keyboard focus', async t => {
  const {context} = await launchVoiceOn(t);
  const tab = await openPlayerMenu(context);
  const panel = tab.getByRole('dialog');
  const settings = panel.getByRole('button', {name: 'Настройки субтитров'});
  await settings.click();
  const source = panel.locator('[data-page=source]');
  await source.click();
  assert.ok(await panel.getByRole('menuitemradio', {checked: true}).evaluate(el => el === document.activeElement));
  await tab.keyboard.press('Escape');
  assert.ok(await source.evaluate(el => el === document.activeElement));
  await source.press('Enter');
  await tab.keyboard.press('ArrowDown');
  await tab.keyboard.press('Enter');
  await source.filter({hasText: 'Распознать речь'}).waitFor();
  assert.ok(await source.evaluate(el => el === document.activeElement));
  await panel.getByRole('button', {name: 'Копировать субтитры'}).click();
  await panel.getByRole('status').filter({hasText: 'для копирования нет'}).waitFor();

  await panel.getByRole('button', {name: 'В меню озвучки'}).click();
  assert.ok(await settings.evaluate(el => el === document.activeElement));
  await settings.press('Enter');
  assert.match(await source.innerText(), /Распознать речь/);
  await tab.keyboard.press('Escape');
  assert.ok(await settings.evaluate(el => el === document.activeElement));
  await tab.keyboard.press('Escape');
  assert.ok(await tab.locator('.voiceon-btn').evaluate(el => el === document.activeElement));
});

test('the subtitles submenu copies a caption track and confirms the result next to the command', async t => {
  const {context} = await launchVoiceOn(t);
  const tab = await openPlayerMenu(context);
  await tab.route('**/api/timedtext?**', r => r.fulfill({json: {
    events: [{tStartMs: 0, dDurationMs: 1000, segs: [{utf8: 'Test captions.'}]}],
  }}));
  await tab.evaluate(() => {
    const p = document.getElementById('movie_player');
    const track = {languageCode: 'en', name: {simpleText: 'English'}};
    p.getPlayerResponse = () => ({videoDetails: {videoId: 'testFixture'},
      captions: {playerCaptionsTracklistRenderer: {captionTracks: [track]}}});
    p.loadModule = p.unloadModule = () => {};
    p.getOption = (_, key) => key === 'tracklist' ? [track] : {};
    p.setOption = (_, key, value) => {
      if (value.languageCode) fetch('/api/timedtext?v=testFixture&lang=en&pot=fixture');
    };
  });
  await context.grantPermissions(['clipboard-read', 'clipboard-write'], {origin: 'https://www.youtube.com'});
  const panel = tab.getByRole('dialog');
  await panel.getByRole('button', {name: 'Настройки субтитров'}).click();
  await panel.getByRole('button', {name: 'Копировать субтитры'}).click();
  await panel.getByRole('status').filter({hasText: 'Скопировано'}).waitFor();
  assert.match(await panel.getByRole('status').innerText(), /2 слова/);
  assert.equal(await tab.evaluate(() => navigator.clipboard.readText()), 'Test captions.');
});
