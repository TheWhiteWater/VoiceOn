import assert from 'node:assert/strict';
import test from 'node:test';
import { eventually, launchVoiceOn, openPlayerMenu, sampleWav, withReaderPopup } from './ui-browser.mjs';

test('Page Reader alone leaves YouTube untouched and never requests translation settings', async t => {
  const {api, context, popup} = await launchVoiceOn(t, {product: 'page-reader'});
  await context.route('https://www.youtube.com/**', r => r.fulfill({contentType: 'text/html',
    body: '<div id="movie_player"><video></video><div class="ytp-right-controls"></div></div>'}));
  const tab = await context.newPage();
  await tab.goto('https://www.youtube.com/watch?v=testFixture');
  const page = await popup();
  await page.locator('#open-settings').click();
  await page.locator('#voice-en').waitFor();
  assert.equal(await tab.locator('.voiceon-btn').count(), 0);
  assert.equal(await page.locator('#tr-kind, #cache-gb').count(), 0);
  assert.equal(api.configReads, 0);
  assert.deepEqual(api.prepares, []);
});

test('both installations can play a story and operate a YouTube track in the same profile', async t => {
  const {api, context, baseFor, workers} = await launchVoiceOn(t, {product: 'both'});
  api.audio = sampleWav(25);
  api.dubResults = [{state:'voicing', done:1, total:3}];
  const player = await openPlayerMenu(context);
  await player.getByRole('switch', {name:'Voice-over'}).click();
  await eventually(() => api.prepares.length === 1, 'The video did not request its track');
  // Chrome will grant an activeTab gesture on a normal site. The loopback test article
  // also belongs to both extensions' explicit local host permission.
  const url = 'http://127.0.0.1:3610/bedtime';
  await context.route(url, r => r.fulfill({contentType:'text/html',
    body:'<html lang="en"><title>The Star in the Teacup</title><article><h1>The Star in the Teacup</h1><p>A fox found a star in his teacup. He blew gently. Up it floated, all the way home.</p></article></html>'}));
  const story = await context.newPage();
  await story.goto(url);
  await story.bringToFront();
  await withReaderPopup(context, baseFor('page-reader'), async read => {
    await read("document.querySelector('#play').click()");
    await eventually(() => read("document.body.dataset.status === 'playing'"), 'The story did not start');
  });
  assert.ok(api.reads.some(r => r.paragraphs.some(s => s.includes('all the way home'))));
  assert.ok((await workers.voiceon.evaluate(() => chrome.storage.session.get('dub'))).dub.on);
  await story.close();
  await eventually(async () => (await workers['page-reader'].evaluate(() => chrome.storage.session.get('state'))).state.status === 'idle',
    'Closing the story did not release its audio');
  assert.ok((await workers.voiceon.evaluate(() => chrome.storage.session.get('dub'))).dub.on);
});
