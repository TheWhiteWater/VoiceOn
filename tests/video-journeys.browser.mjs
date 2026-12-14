import assert from 'node:assert/strict';
import test from 'node:test';
import {eventually} from './ui-browser.mjs';
import {expectStopped, expectTrack, switchDub, videoJourneys} from './video-journey-fixture.mjs';

test('V01 navigation during preparation cancels A and a late status cannot play over B', async t => {
  const {open, holdResponse, prepares, cancels, trackReads, withAudio} = await videoJourneys(t);
  const late = holdResponse('/dub/status', 'filmA000001');
  try {
    const tab = await open('filmA000001');
    await switchDub(tab);
    await eventually(() => prepares.includes('filmA000001'), 'A did not start preparing');
    await late.waitForRequest();
    await tab.getByRole('link', {name: 'Film B'}).click();
    await eventually(() => cancels.includes('filmA000001'), 'A was not cancelled when B opened');
    await switchDub(tab);
    await withAudio(async read => {
      await expectTrack(read, 'filmB000001');
      late.release();
      await tab.locator('#voiceon-subs').filter({hasText: 'Translation filmB000001'}).waitFor();
      const whenReady = await read('dubAudio.currentTime');
      await eventually(() => read(`dubAudio.currentTime > ${whenReady + 0.6}`), 'B stopped after the late response');
      await expectTrack(read, 'filmB000001');
      assert.deepEqual(trackReads, ['filmB000001']);
      assert.deepEqual(prepares, ['filmA000001', 'filmB000001']);
    });
  } finally { late.release(); }
});

test('V02 leaving a playing film gives B the original sound; browser Back restores only A', async t => {
  const {open, prepares, cancels, withAudio} = await videoJourneys(t);
  const tab = await open('filmA000001');
  await switchDub(tab);
  await withAudio(async read => {
    await expectTrack(read, 'filmA000001');
    await tab.getByRole('link', {name: 'Film B'}).click();
    await eventually(() => cancels.includes('filmA000001'), 'Leaving the film did not cancel its dub');
    await expectStopped(read);
    await eventually(() => tab.locator('video').evaluate(v => !v.paused && v.currentTime > 0.3),
      'B must play its own media without the translation from A');
    assert.equal(await tab.locator('#voiceon-subs').count(), 0);
    assert.deepEqual(prepares, ['filmA000001']);
    await tab.goBack();
    await expectTrack(read, 'filmA000001');
    await tab.locator('#voiceon-subs').filter({hasText: 'Translation filmA000001'}).waitFor();
    assert.deepEqual(prepares, ['filmA000001', 'filmA000001']);
  });
});

test('V03 rapid A to B to C ignores unfinished track downloads from both previous films', async t => {
  const {open, holdResponse, withAudio, cancels} = await videoJourneys(t);
  const a = holdResponse('/dub/track', 'filmA000001'), b = holdResponse('/dub/track', 'filmB000001');
  try {
    const tab = await open('filmA000001');
    await switchDub(tab);
    await a.waitForRequest();
    await tab.getByRole('link', {name: 'Film B'}).click();
    await eventually(() => cancels.includes('filmA000001'), 'A did not release ownership');
    await switchDub(tab);
    await b.waitForRequest();
    await tab.getByRole('link', {name: 'Film C'}).click();
    await eventually(() => cancels.includes('filmB000001'), 'B did not release ownership');
    await switchDub(tab);
    await withAudio(async read => {
      await expectTrack(read, 'filmC000001');
      b.release(); a.release();
      const start = await read('dubAudio.currentTime');
      await eventually(() => read(`dubAudio.currentTime > ${start + 0.7}`), 'Playback stopped after stale downloads');
      await expectTrack(read, 'filmC000001');
      await tab.locator('#voiceon-subs').filter({hasText: 'Translation filmC000001'}).waitFor();
    });
  } finally { a.release(); b.release(); }
});

test('V04 turning off dubbing forgets that film when following a link and returning', async t => {
  const {open, prepares, withAudio} = await videoJourneys(t);
  const tab = await open('filmA000001');
  await switchDub(tab);
  await withAudio(async read => {
    await expectTrack(read, 'filmA000001');
    await switchDub(tab);
    await expectStopped(read);
    await tab.getByRole('link', {name: 'Film B'}).click();
    await tab.goBack();
    await eventually(() => tab.locator('video').evaluate(v => !v.paused && v.currentTime > 1.2),
      'A did not resume its own original sound on return');
    await expectStopped(read);
    assert.deepEqual(prepares, ['filmA000001']);
  });
});

test('V05 enabling B in another tab transfers the dub; closing B stops its audio', async t => {
  const {open, prepares, cancels, withAudio} = await videoJourneys(t);
  const a = await open('filmA000001');
  await switchDub(a);
  await withAudio(async read => {
    await expectTrack(read, 'filmA000001');
    const b = await open('filmB000001');
    await switchDub(b);
    await expectTrack(read, 'filmB000001');
    assert.ok(cancels.includes('filmA000001'));
    await b.close();
    await expectStopped(read);
    await eventually(() => cancels.includes('filmB000001'), 'Closing the owner tab did not cancel B');
    await a.reload();
    await eventually(() => a.locator('video').evaluate(v => v.readyState >= 2), 'Reloaded original did not load');
    await a.locator('#play-original').click();
    await eventually(() => a.locator('video').evaluate(v => !v.paused && v.currentTime > 1.2),
      'A seized or stopped playback after closing B');
    await expectStopped(read);
    assert.deepEqual(prepares, ['filmA000001', 'filmB000001']);
  });
});

test('V06 native pause, seek while paused, resume and speed apply to the translated track', async t => {
  const {open, withAudio} = await videoJourneys(t);
  const tab = await open('filmA000001');
  await switchDub(tab);
  await withAudio(async read => {
    await expectTrack(read, 'filmA000001');
    const original = tab.locator('video');
    await original.evaluate(v => v.pause());
    await eventually(() => read('dubAudio.paused'), 'Native pause did not stop the translation');
    await original.evaluate(v => { v.currentTime = 12; });
    await eventually(() => read('dubAudio.paused && Math.abs(dubAudio.currentTime - 12) < 0.25'),
      'Paused seek left the translation at the old position');
    await original.evaluate(v => { v.playbackRate = 1.5; return v.play(); });
    await eventually(() => read('!dubAudio.paused && dubAudio.currentTime > 12.25 && Math.abs(dubAudio.playbackRate - 1.5) < 0.08'),
      'Translation did not resume at the selected time and speed');
  });
});

test('V07 the native mute silences the translation and unmute restores it', async t => {
  const {open, withAudio} = await videoJourneys(t, {measureSound: true});
  const tab = await open('filmA000001');
  await switchDub(tab);
  await withAudio(async read => {
    await expectTrack(read, 'filmA000001');
    await eventually(() => read('translationLevel() > 0.02'), 'The test tone did not start');
    const original = tab.locator('video');
    await original.evaluate(v => { v.muted = true; });
    await eventually(() => read('translationLevel() < 0.001'),
      'The translated track continues at normal volume while the video is muted');
    await original.evaluate(v => { v.muted = false; });
    await eventually(() => read('translationLevel() > 0.02'), 'Cannot unmute the translation');
  });
});

test('V08 lowering native volume lowers the translation without changing its VoiceOn slider', async t => {
  const {open, withAudio} = await videoJourneys(t, {measureSound: true});
  const tab = await open('filmA000001');
  await switchDub(tab);
  await withAudio(async read => {
    await expectTrack(read, 'filmA000001');
    const before = await eventually(async () => {
      const rms = await read('translationLevel()');
      return rms > 0.08 && rms;
    }, 'Could not measure the original level of the test tone');
    const volume = tab.locator('#voiceon-panel input[data-set=volume]');
    await volume.press('Home');
    await eventually(() => read('translationLevel() < 0.001'), 'VoiceOn’s own slider did not silence the test tone');
    await volume.press('End');
    await eventually(() => read(`translationLevel() > ${before * 0.8}`), 'VoiceOn’s slider did not restore the test tone');
    await tab.locator('video').evaluate(v => { v.volume = 0.2; });
    await eventually(async () => {
      const rms = await read('translationLevel()');
      return rms > before * 0.1 && rms < before * 0.35;
    }, 'The native volume is 20% but the signal from the translation did not become quieter');
    assert.equal(await volume.inputValue(), '1');
  });
});

test('V09 switching the dub off preserves the volume last chosen on the native player', async t => {
  const {open, withAudio} = await videoJourneys(t);
  const tab = await open('filmA000001');
  await tab.locator('video').evaluate(v => { v.volume = 0.8; });
  await switchDub(tab);
  await withAudio(async read => {
    await expectTrack(read, 'filmA000001');
    await tab.locator('video').evaluate(v => { v.volume = 0.2; });
    await switchDub(tab);
    await expectStopped(read);
    assert.equal(await tab.locator('video').evaluate(v => v.volume), 0.2, 'Turning off the dub raised the original volume');
  });
});

test('V10 the film translation goes silent during an advertisement and returns at the film playhead', async t => {
  const {open, withAudio} = await videoJourneys(t, {measureSound: true});
  const tab = await open('filmA000001');
  await switchDub(tab);
  await withAudio(async read => {
    await expectTrack(read, 'filmA000001');
    await eventually(() => read('translationLevel() > 0.02'), 'The test tone did not start');
    const player = tab.locator('#movie_player');
    await player.evaluate(p => { p.classList.add('ad-showing'); });
    await eventually(() => read('translationLevel() < 0.001'),
      'The film translation keeps playing over the advertisement');
    assert.ok(await tab.locator('video').evaluate(v => !v.paused), 'Original advertisement was paused');
    await player.evaluate(p => { p.querySelector('video').currentTime = 9; p.classList.remove('ad-showing'); });
    await eventually(() => read('translationLevel() > 0.02 && dubAudio.currentTime >= 9'),
      'The translation did not return at the resumed film position');
  });
});

test('V11 opening a different watch URL as a full page releases the previous film', async t => {
  const {open, withAudio} = await videoJourneys(t);
  const tab = await open('filmA000001');
  await switchDub(tab);
  await withAudio(async read => {
    await expectTrack(read, 'filmA000001');
    // Pasting an address into the same tab replaces the document and never emits yt-navigate-start.
    await tab.goto('https://www.youtube.com/watch?v=filmB000001');
    await eventually(() => tab.locator('video').evaluate(v => v.readyState >= 2), 'B did not load');
    await tab.locator('#play-original').click();
    await eventually(() => tab.locator('video').evaluate(v => !v.paused && v.currentTime > 0.5), 'B did not play');
    const state = await read('({paused:dubAudio.paused, muted:dubAudio.muted, volume:dubAudio.volume, at:dubAudio.currentTime})');
    assert.ok(state.paused || state.muted || state.volume === 0,
      'B has started, but A is still audible: ' + JSON.stringify(state));
    await tab.locator('.voiceon-btn').click();
    const toggle = tab.locator('#voiceon-panel [data-act=switch]');
    await eventually(async () => await toggle.getAttribute('aria-checked') === 'false',
      'B shows its translation as switched on although only A was dubbed');
    await toggle.click();
    await expectTrack(read, 'filmB000001');
  });
});

test('V12 reloading a dubbed film in its original tab restores the correct track and subtitles', async t => {
  const {open, prepares, withAudio} = await videoJourneys(t);
  const tab = await open('filmA000001');
  await switchDub(tab);
  await withAudio(async read => {
    await expectTrack(read, 'filmA000001');
    await tab.reload();
    await eventually(() => prepares.length >= 2, 'The reloaded page did not request its remembered translation');
    // Give the freshly reloaded document a viewer gesture, as when pressing YouTube's Play.
    await eventually(() => tab.locator('video').evaluate(v => v.readyState >= 2), 'Reloaded original did not load');
    await tab.locator('#play-original').click();
    await expectTrack(read, 'filmA000001');
    await tab.locator('#voiceon-subs').filter({hasText: 'Translation filmA000001'}).waitFor();
    assert.deepEqual(prepares, ['filmA000001', 'filmA000001']);
  });
});

test('V13 leaving while a new translation is queued cancels the job once its id arrives', async t => {
  const {open, uncached, status, holdResponse, cancels, trackReads, withAudio} = await videoJourneys(t);
  uncached.add('filmA000001');
  status.filmA000001 = {state: 'voicing', done: 0, total: 12};
  // The server has accepted the non-check request but its response has not yet reached the extension.
  const late = holdResponse('/dub/prepare', 'filmA000001');
  try {
    const tab = await open('filmA000001');
    await switchDub(tab);
    await late.waitForRequest();
    await tab.getByRole('link', {name: 'Film B'}).click();
    await tab.locator('.voiceon-btn[data-state=idle]').waitFor();
    await switchDub(tab);
    await withAudio(async read => {
      await expectTrack(read, 'filmB000001');
      late.release();
      await eventually(() => cancels.includes('filmA000001'),
        'A was already queued on the server, but its late job id was discarded without cancellation');
      assert.deepEqual(trackReads, ['filmB000001']);
      await expectTrack(read, 'filmB000001');
    });
  } finally { late.release(); }
});

test('changing both levels while muted stays silent and unmuting applies both levels', async t => {
  const {open, withAudio, context} = await videoJourneys(t, {measureSound: true});
  const tab = await open('filmA000001');
  await switchDub(tab);
  await withAudio(async read => {
    await expectTrack(read, 'filmA000001');
    const before = await eventually(async () => {
      const rms = await read('translationLevel()');
      return rms > 0.16 && rms;
    }, 'The test tone did not start');
    const original = tab.locator('video');
    await original.evaluate(v => { v.muted = true; v.volume = 0.5; });
    await eventually(() => read('translationLevel() < 0.001'), 'The translation did not mute');
    const volume = tab.locator('#voiceon-panel input[data-set=volume]');
    await volume.press('Home');
    for (let step = 0; step < 10; step++) await volume.press('ArrowRight');
    const worker = context.serviceWorkers()[0];
    await eventually(() => worker.evaluate(async () => (await chrome.storage.local.get('dubVolume')).dubVolume === 0.5),
      'The adjustment did not reach the mixer');
    const mutedAt = await read('dubAudio.currentTime');
    await eventually(() => read(`dubAudio.currentTime > ${mutedAt + 0.8}`), 'Playback stopped while muted');
    assert.ok(await read('translationLevel() < 0.001'), 'Changing the mix overrode native mute');
    await original.evaluate(v => { v.muted = false; });
    const unmutedAt = await read('dubAudio.currentTime');
    await eventually(() => read(`dubAudio.currentTime > ${unmutedAt + 0.6}`), 'Playback stopped after unmuting');
    const ratio = (await read('translationLevel()')) / before;
    assert.ok(ratio > 0.22 && ratio < 0.28, `After unmuting, expected 25% of the initial level and measured ${ratio}`);
  });
});

test('a late prepare response preserves the same job when the viewer is already returning to it', async t => {
  const {open, holdResponse, status, uncached, cancels, withAudio, context} = await videoJourneys(t);
  const film = 'filmA000001', ready = status[film];
  status[film] = {state: 'voicing', done: 0, total: 1};
  uncached.add(film);
  const initial = holdResponse('/dub/prepare', film);
  let returning;
  try {
    const tab = await open(film);
    await switchDub(tab);
    await initial.waitForRequest();
    await tab.getByRole('link', {name: 'Film B'}).click();
    await tab.locator('.voiceon-btn[data-state=idle]').waitFor();
    returning = holdResponse('/dub/prepare', film);
    await tab.goBack();
    await returning.waitForRequest();
    const worker = context.serviceWorkers()[0];
    const countCompleted = () => worker.evaluate(() => performance.getEntriesByName(
      'http://127.0.0.1:3610/dub/prepare').length);
    const completed = await countCompleted();
    initial.release();
    await initial.sent;
    await eventually(async () => (await countCompleted()) > completed, 'The worker never received the first response');
    status[film] = ready;
    returning.release();
    await withAudio(async read => {
      await expectTrack(read, film);
      const at = await read('dubAudio.currentTime');
      await eventually(() => read(`dubAudio.currentTime > ${at + 0.5}`), 'The reclaimed dub stopped');
    });
    assert.ok(!cancels.includes(film), 'Late cancellation addressed the current film’s job');
  } finally { initial.release(); returning?.release(); }
});

test('leaving YouTube in the same tab stops its translation and Back restores the film', async t => {
  const {open, withAudio, cancels, context} = await videoJourneys(t);
  const film = 'filmA000001', story = 'https://reader.example/story';
  await context.route(story, route => route.fulfill({contentType: 'text/html',
    body: '<title>Story</title><article>A different page.</article>'}));
  const tab = await open(film);
  await switchDub(tab);
  await withAudio(async read => {
    await expectTrack(read, film);
    await tab.goto(story);
    assert.equal(await tab.title(), 'Story');
    await expectStopped(read);
    await eventually(() => cancels.includes(film), 'The film’s job was not released on leaving YouTube');
    await tab.goBack();
    await tab.locator('#play-original').click();
    await expectTrack(read, film);
  });
});

for (const state of ['voicing','translating']) test('adaptive release plays FLAC while still ' + state, async t => {
  const {execFileSync} = await import('node:child_process');
  const firstPiece = execFileSync('ffmpeg', ['-v','error','-f','lavfi','-i','sine=frequency=330:sample_rate=24000:duration=22',
    '-c:a','flac','-f','mp4','-movflags','+empty_moov+frag_keyframe+default_base_moof','-']);
  const {open,status,withAudio} = await videoJourneys(t,{firstPiece});
  status.filmA000001 = {state, done:1,total:2,edges:[0,22,31],ready:[0],whole:false,voice_cost:0.18};
  const tab=await open('filmA000001');
  await switchDub(tab);
  await withAudio(async read => {
    await eventually(() => read('dubAudio && !dubAudio.paused && dubAudio.currentTime > 0.7'),
      'first fragment did not play');
    assert.equal(await tab.locator('video').evaluate(v=>v.paused),false);
    assert.equal(status.filmA000001.state,state);
  });
});
