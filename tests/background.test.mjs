// node --test tests/background.test.mjs — the scenarios of docs/spec/dub-behavior.html (version 7), with the real
// background.js and dub.js on a fake Chrome, YouTube page and server (tests/harness.mjs; docs/spec/video-dub.md).
import test from 'node:test';
import assert from 'node:assert/strict';
import { Bench, FakeServer } from './harness.mjs';

const on = (b, tab = 7) => b.fromPage({ type: 'dub-switch' }, tab);
const status = async (b, tab = 7) => (await b.state(tab)).status;
const opened = (b) => b.player.some((m) => m.type === 'track-open');
const near = (a, x) => Math.abs(a - x) < 1e-9;

// a long dub: `pieces` of 30 s; which are ready is given by the test (a list, or a function of the job's step)
const slowServer = (ready, pieces = 20) => {
  const s = new FakeServer({ steps: ['queued', 'translating', ...Array(4000).fill('voicing'), 'ready'] });
  s.allPieces = pieces;
  s.pieceAt = typeof ready === 'function' ? ready : () => ready;
  return s;
};
const range = (a, b) => Array.from({ length: b - a }, (_, k) => a + k);
const watching = (b, t = 0, duration = 600) => { b.video.currentTime = t; b.video.duration = duration; };

// ---- start ------------------------------------------------------------------------------------------------------
test('start: the video waits with a note until 3 minutes from the playhead are voiced, then plays by itself', async () => {
  let ready = [];
  const s = slowServer(() => ready);
  const b = new Bench(s); watching(b);
  await on(b);
  await b.until(() => b.video.paused, 'held');
  assert.equal(await status(b), 'waiting');
  await b.until(() => /Preparing voice-over|Retrieving captions|Translating captions|Generating speech/.test(b.note()), `a stage note: "${b.note()}"`);
  ready = range(0, 5);                               // 2:30
  await b.until(() => /Waiting for voice-over: 2:30 of 3:00 ready/.test(b.note()), `progress: "${b.note()}"`);
  await b.settle(50);
  assert.equal(b.video.paused, true, '2:30 is not enough');
  ready = range(0, 6);
  await b.until(() => !b.video.paused, 'plays by itself');
  assert.equal(await status(b), 'playing');
  assert.equal(b.note(), '', 'the note is gone');
  assert.equal(s.prepares[0].pos, 0, 'the server voices from the playhead');
});

test('start: a dub made before plays at once', async () => {
  const b = new Bench(new FakeServer({ ready: true }));
  await on(b);
  await b.until(async () => (await status(b)) === 'playing', 'playing');
  assert.equal(b.video.paused, false);
  assert.ok(opened(b));
});

test('start: with less than 3 minutes of speech left, all of it is waited for', async () => {
  let ready = [17];
  const b = new Bench(slowServer(() => ready)); watching(b, 520);
  await on(b);
  await b.until(() => /0:20 of 1:20 ready/.test(b.note()), `note: "${b.note()}"`);   // 520 -> 600, voiced to 540
  assert.equal(b.video.paused, true);
  ready = [17, 18, 19];
  await b.until(() => !b.video.paused, 'plays');
});

test('playing a completed dub tells the cache which film is still in use', async () => {
  const server = new FakeServer({ ready: true });
  server.whole = true;
  const bench = new Bench(server);
  watching(bench);
  await on(bench);
  await bench.until(() => bench.player.some(m => m.type === 'track-whole'));
  bench.video.seek(12);
  bench.tickPage();
  await bench.until(() => server.positions.some(p => p.t === 12), 'No playhead update for the completed film');
});

test('start: play pressed while waiting is undone, the video waits on', async () => {
  const b = new Bench(slowServer(range(0, 2))); watching(b);
  await on(b);
  await b.until(() => /Waiting for voice-over/.test(b.note()), 'waiting');
  b.video.play();
  assert.equal(b.video.paused, true, 'paused again at once');
  assert.equal(await status(b), 'waiting');
});

test('start: a seek while waiting waits from the new place, and the server voices it first', async () => {
  let ready = range(0, 3);
  const s = slowServer(() => ready);
  const b = new Bench(s); watching(b);
  await on(b);
  await b.until(() => /Waiting for voice-over/.test(b.note()), 'waiting');
  b.video.seek(300); b.tickPage();
  await b.until(() => s.positions.some((p) => p.t === 300), 'the server is told');
  await b.until(() => /0:00 of 3:00 ready/.test(b.note()), `note: "${b.note()}"`);
  ready = range(10, 16);
  await b.until(() => !b.video.paused, 'plays from 5:00');
  assert.equal(b.video.currentTime, 300);
});

test('start: switched off while waiting, the video is left as it is and its sound given back', async () => {
  const b = new Bench(slowServer([])); watching(b);
  await on(b);
  await b.until(() => b.video.paused, 'held');
  await on(b);                                       // the switch again: off
  await b.until(async () => (await status(b)) === 'off', 'off');
  await b.settle();
  assert.equal(b.video.paused, true, 'not played by us');
  assert.equal(b.note(), '');
  assert.equal(b.video.volume, 1);
  assert.ok(b.player.every((m) => m.type !== 'track-open'), 'no track after switching off');
});

test('start: a video without captions is dubbed all the same', async () => {
  const s = new FakeServer(); const b = new Bench(s);
  await on(b);
  await b.until(async () => (await status(b)) === 'playing', 'playing');
  assert.equal(s.prepares[0].captions, undefined);
});

// ---- watching -----------------------------------------------------------------------------------------------------
test('watching: a seek into the voiced part with 3 minutes ahead plays on', async () => {
  const b = new Bench(slowServer(range(0, 20))); watching(b);
  await on(b);
  await b.until(() => !b.video.paused, 'playing');
  b.video.seek(200);
  await b.settle(20);
  assert.equal(b.video.paused, false);
  assert.equal(b.video.currentTime, 200);
});

test('watching: a seek to where less than 3 minutes are voiced waits there and goes on by itself', async () => {
  let ready = range(0, 8);
  const s = slowServer(() => ready);
  const b = new Bench(s); watching(b);
  await on(b);
  await b.until(() => !b.video.paused, 'playing');
  b.video.seek(150);                                 // voiced to 4:00: 1:30 ahead
  assert.equal(b.video.paused, true, 'paused at once');
  assert.equal(b.video.currentTime, 150, 'not sent back');
  await b.until(() => /1:30 of 3:00 ready/.test(b.note()), `note: "${b.note()}"`);
  b.tickPage();
  await b.until(() => s.positions.some((p) => p.t === 150), 'the server is told');
  ready = range(0, 11);
  await b.until(() => !b.video.paused, 'goes on');
});

test('watching: YouTube pausing the video itself during a jump does not end the waiting', async () => {
  let ready = range(0, 8);
  const s = slowServer(() => ready);
  const b = new Bench(s); watching(b);
  await on(b);
  await b.until(() => !b.video.paused, 'playing');
  const v = b.video;                                 // as YouTube's seekTo on a live page: seeking, its own pause, seeked
  v.currentTime = 150; v.seeking = true; v.emit('seeking'); v.pause(); v.seeking = false; v.emit('seeked');
  await b.until(() => /1:30 of 3:00 ready/.test(b.note()), `waiting with a note: "${b.note()}"`);
  ready = range(0, 11);
  await b.until(() => !b.video.paused, 'goes on by itself');
});

test('watching: a jump is held from its start, before the video has loaded the new place', async () => {
  const b = new Bench(slowServer(() => range(0, 8))); watching(b);
  await on(b);
  await b.until(() => !b.video.paused, 'playing');
  const v = b.video;                                 // seeking to a place YouTube is still loading: no seeked yet
  v.currentTime = 150; v.seeking = true; v.emit('seeking');
  assert.equal(v.paused, true, 'paused while it loads, no original sound in between');
  await b.until(() => /1:30 of 3:00 ready/.test(b.note()), `waiting with a note: "${b.note()}"`);
});

test('start: YouTube pausing the video itself while it waits (no click or key) does not end the waiting', async () => {
  let ready = [];
  const s = slowServer(() => ready);
  const b = new Bench(s); watching(b);
  await on(b);
  await b.until(() => /Waiting for voice-over/.test(b.note()), `waiting: "${b.note()}"`);
  b.nav.userActivation.isActive = false;             // as YouTube's own play and pause while the page loads
  const v = b.video;                                 // play() and pause() both done before their events are handled
  v.paused = true; v.emit('play'); v.emit('pause');
  b.nav.userActivation.isActive = true;
  ready = range(0, 8);
  await b.until(() => !b.video.paused, 'goes on by itself once voiced');
});

test('watching: the playhead reaching the part not voiced yet waits there', async () => {
  let ready = range(0, 6);
  const b = new Bench(slowServer(() => ready)); watching(b);
  await on(b);
  await b.until(() => !b.video.paused, 'playing');
  b.video.currentTime = 181; b.video.emit('timeupdate');
  assert.equal(b.video.paused, true);
  await b.until(() => /Waiting for voice-over/.test(b.note()), 'note');
  ready = range(0, 13);
  await b.until(() => !b.video.paused, 'goes on');
});

test('watching: the person\'s pause stays; their play goes on only with 3 minutes ahead', async () => {
  let ready = range(0, 6);
  const b = new Bench(slowServer(() => ready)); watching(b);
  await on(b);
  await b.until(() => !b.video.paused, 'playing');
  b.video.pause();
  await b.settle(30); b.tickPage(); await b.settle(30);
  assert.equal(b.video.paused, true, 'not played again by us');
  assert.equal(await status(b), 'paused');
  assert.equal(b.note(), '');
  b.video.currentTime = 100;                         // the person moved while paused: 1:40 voiced ahead
  b.video.play();
  assert.equal(b.video.paused, true, 'held');
  assert.equal(await status(b), 'waiting');
  ready = range(0, 10);
  await b.until(() => !b.video.paused, 'goes on');
});

// ---- YouTube ------------------------------------------------------------------------------------------------------
test('YouTube: its volume slider is left alone, the video is lowered only where it is voiced', async () => {
  const s = new FakeServer({ ready: true });
  const b = new Bench(s);
  await b.fromPage({ type: 'dub-set', voice: 'omnivoice:male, low pitch', voiceLang: 'ru' });
  await on(b);
  await b.until(async () => (await status(b)) === 'playing', 'playing');
  assert.equal(s.prepares[0].voice, 'omnivoice:male, low pitch');
  await b.settle();
  assert.ok(near(b.video.volume, 0.2), 'lowered to 20%');
  await b.fromPage({ type: 'dub-set', duck: 0.5 });
  await b.settle();
  assert.ok(near(b.video.volume, 0.5));
  await b.fromPage({ type: 'dub-set', volume: 0.7 });
  assert.equal(b.player.at(-1).type, 'track-set'); assert.equal(b.player.at(-1).volume, 0.7);
});

test('YouTube: an ad is left alone and its time is not sent to the server', async () => {
  const s = slowServer(range(0, 2));
  const b = new Bench(s); watching(b);
  await on(b);
  await b.until(() => b.video.paused, 'held');
  b.ad = true;
  b.video.play();                                    // YouTube plays the ad
  b.video.currentTime = 15; b.tickPage(); await b.settle(30);
  assert.equal(b.video.paused, false, 'the ad plays');
  assert.ok(!s.positions.some((p) => p.t === 15), 'the ad\'s time is not the video\'s');
});

// ---- settings -----------------------------------------------------------------------------------------------------
test('settings: another language makes a new dub from the playhead, held like the first one', async () => {
  const s = new FakeServer({ ready: true });
  const b = new Bench(s);
  await on(b);
  await b.until(async () => (await status(b)) === 'playing', 'playing');
  s.readyAtOnce = false;
  await b.fromPage({ type: 'dub-set', lang: 'en' });
  await b.until(() => s.prepares.length === 2, 'a second dub');
  assert.equal(s.prepares[1].lang, 'en');
  assert.equal(b.video.paused, true, 'held meanwhile');
  await b.until(async () => (await status(b)) === 'playing', 'playing again');
  assert.equal((await b.state()).dubLang, 'en');
});

test('settings: a caption track picked for this video is asked for; for another video it is not', async () => {
  const s = new FakeServer({ ready: true });
  const b = new Bench(s);
  await b.fromPage({ type: 'dub-set', source: 'en', video: b.videoId });
  await on(b);
  await b.until(() => s.prepares.length === 1, 'prepare');
  assert.equal(s.prepares[0].source, 'en');
  await b.fromPage({ type: 'dub-set', source: 'whisper', video: 'otherotherx' });
  await b.until(() => s.prepares.length === 2, 'made again');
  assert.equal(s.prepares[1].source, undefined);
});

test('settings: our subtitles can be switched off and stay off', async () => {
  const b = new Bench(new FakeServer({ ready: true }));
  await b.fromPage({ type: 'dub-set', subs: false });
  await on(b);
  await b.until(async () => (await status(b)) === 'playing', 'playing');
  const dub = b.tabs.get(7).__voiceOnDub;
  assert.equal(dub.subsShown(), false);
  await b.fromPage({ type: 'dub-set', subs: true });
  await b.settle();
  assert.equal(dub.subsShown(), true);
  assert.equal(b.local.subs, true, 'kept for the next video');
});

// ---- failures: nothing but the switch turns the dub off ---------------------------------------------------------
for (const [reason, expected] of [['limit', /usage limit/], ['incomplete', /incomplete translation/],
    ['length', /model limit/], ['invalid_script', /validation/], ['', /Full translation failed/]]) {
  test('translation stops without resubmission: ' + (reason || 'local'), async () => {
    const s = new FakeServer({steps:['queued','translating','ready']});
    s.failWith = 'Untranslated';
    const status = s.status.bind(s);
    s.status = (...args) => ({...status(...args), edges:[], translation_error:true, chatgpt_error:!!reason, chatgpt_reason:reason});
    const b = new Bench(s);
    await on(b);
    await b.until(() => expected.test(b.note()), 'translation failure reason');
    assert.equal(s.prepares.length, 1);
    assert.equal((await b.state()).canChangeTranslator, true);
    assert.equal(opened(b), false);
  });
}

test('failures: a failed job keeps the dub on, says so, and is made again', async () => {
  const s = new FakeServer(); s.failWith = 'RuntimeError: CUDA out of memory';
  const b = new Bench(s);
  await on(b);
  await b.until(() => /Voice-over failed. Retrying/.test(b.note()), `note: "${b.note()}"`);
  await b.until(() => s.prepares.length >= 2, 'asked again');
  assert.equal((await b.state()).on, true, 'still on');
  assert.equal(b.video.paused, true, 'still waiting');
  assert.ok(s.logs.some((l) => l.area === 'dub' && /CUDA/.test(l.message) && l.video === b.videoId), 'logged');
  s.failWith = null;
  await b.until(async () => (await status(b)) === 'playing', 'playing once it works');
});

test('failures: a server away for long is waited for with a note, the dub goes on when it is back', async () => {
  const s = new FakeServer({ steps: ['queued', 'translating', 'translating', 'voicing', 'ready'] });
  const b = new Bench(s);
  await on(b);
  await b.until(async () => (await b.state()).prep?.state === 'translating', 'translating');
  s.up = false;
  await b.until(() => /Waiting for the voice-over server/.test(b.note()), `note: "${b.note()}"`);
  await b.settle(300);
  assert.equal((await b.state()).on, true, 'still on after a long time');
  s.up = true;
  await b.until(async () => (await status(b)) === 'playing', 'playing');
});

test('failures: a server restarted gets the job again with the same settings', async () => {
  const s = new FakeServer({ steps: ['queued', 'translating', 'translating', 'translating', 'voicing', 'ready'] });
  const b = new Bench(s);
  await on(b);
  await b.until(async () => (await b.state()).prep?.state === 'translating', 'translating');
  s.restart();
  await b.until(() => s.prepares.length === 2, 'asked again');
  assert.deepEqual(s.prepares[1], s.prepares[0]);
  await b.until(async () => (await status(b)) === 'playing', 'playing');
});

test('failures: a piece the player could not take opens the track again; the dub stays on', async () => {
  const b = new Bench(new FakeServer({ ready: true }));
  await on(b);
  await b.until(async () => (await status(b)) === 'playing', 'playing');
  const before = b.player.filter((m) => m.type === 'track-open').length;
  await b.toBackground({ to: 'bg', type: 'track-error', message: 'append failed' }, {});
  await b.until(() => b.player.filter((m) => m.type === 'track-open').length > before, 'opened again');
  assert.equal((await b.state()).on, true);
  assert.ok(near(b.video.volume, 0.2), 'still lowered');
});

test('failures: the player Chrome closed after 30 s of silence is made again with the track, at the playhead', async () => {
  const b = new Bench(new FakeServer({ ready: true }));
  await on(b);
  await b.until(async () => (await status(b)) === 'playing', 'playing');
  const before = b.player.filter((m) => m.type === 'track-open').length;
  b.offscreen = false;                               // held or paused for 30 s: Chrome closed the offscreen document
  b.video.currentTime = 42;
  for (let i = 0; i < 5; i++) { b.tickPage(); await b.settle(5); }   // the page reports where the video is
  await b.until(() => b.offscreen && b.player.filter((m) => m.type === 'track-open').length > before, 'made again');
  assert.equal(b.player.filter((m) => m.type === 'track-open').at(-1).pos, 42, 'from the playhead');
  await b.until(() => b.player.some((m) => m.type === 'track-more'), 'given the pieces');
  assert.equal((await b.state()).on, true);
});

// ---- seams (docs/spec/video-dub.md, «Стыки», 0.17): the player reaches the end of a piece with a hold and plays it;
// the video waits there, at the seam itself, until the player says the voice finished ------------------------------
async function atSeam() {
  const s = new FakeServer({ ready: true }); s.holds = { 0: 2.1 };
  const b = new Bench(s);
  b.video.currentTime = 25;
  await on(b);
  await b.until(async () => (await status(b)) === 'playing', 'playing');
  await b.until(() => b.player.some((m) => m.type === 'track-more' && m.holds?.[0] === 2.1), 'the player knows the holds');
  b.video.advance(5.04); await b.settle(20);          // a hair past the seam at 30 when the player reaches it
  await b.toBackground({ to: 'bg', type: 'seam', k: 0, at: 30 }, {});
  await b.settle(20);
  return b;
}

test('seams: at a seam with a hold the video waits at the seam itself while the voice finishes, then goes on', async () => {
  const b = await atSeam();
  assert.equal(b.video.paused, true, 'waits');
  assert.ok(Math.abs(b.video.currentTime - 30) < 1e-9, `put back on the seam: ${b.video.currentTime}`);
  assert.equal(await status(b), 'playing', 'the dub is playing: no waiting, no note');
  assert.equal(b.note(), '');
  assert.ok(!b.player.some((m) => m.type === 'hold-stop'), 'our own step back to the seam is not a jump');
  await b.toBackground({ to: 'bg', type: 'hold-done' }, {});
  await b.until(() => !b.video.paused, 'goes on after the voice');
});

test('seams: a jump during the wait ends it and the voice stops', async () => {
  const b = await atSeam();
  b.video.seek(20); await b.settle(20);
  assert.ok(b.player.some((m) => m.type === 'hold-stop'), 'the voice stops');
  await b.toBackground({ to: 'bg', type: 'hold-done' }, {});   // nothing more happens
  await b.settle(20);
  assert.equal(b.video.currentTime, 20);
});

test('seams: the person pressing play during the wait ends it', async () => {
  const b = await atSeam();
  b.video.play(); await b.settle(20);
  assert.equal(b.video.paused, false);
  assert.ok(b.player.some((m) => m.type === 'hold-stop'), 'the voice stops');
});

test('seams: a video the person paused is not played by the end of the voice', async () => {
  const s = new FakeServer({ ready: true }); s.holds = { 0: 2.1 };
  const b = new Bench(s); b.video.currentTime = 29;
  await on(b);
  await b.until(async () => (await status(b)) === 'playing', 'playing');
  b.video.pause(); await b.settle(20);                // the person's pause, just before the seam
  await b.toBackground({ to: 'bg', type: 'seam', k: 0, at: 30 }, {});
  await b.toBackground({ to: 'bg', type: 'hold-done' }, {});
  await b.settle(20);
  assert.equal(b.video.paused, true);
});

test('failures: a worker put to sleep while the dub is made picks it up when woken', async () => {
  const s = new FakeServer({ steps: ['queued', 'translating', 'translating', 'translating', 'voicing', 'ready'] });
  const b = new Bench(s);
  await on(b);
  await b.until(async () => (await b.state()).prep?.state === 'translating', 'translating');
  b.boot();
  await b.until(async () => (await status(b)) === 'playing', 'playing');
  assert.equal(s.prepares.length, 1, 'the same job');
});

// ---- tabs and videos ----------------------------------------------------------------------------------------------
test('videos: another video in the tab plays as it is; the dubbed one is dubbed again when shown again', async () => {
  const s = new FakeServer({ ready: true });
  const b = new Bench(s);
  await on(b);
  await b.until(async () => (await status(b)) === 'playing', 'playing');
  b.navigate(7, 'otherotherx');
  await b.until(async () => (await status(b)) === 'off', 'off for the other video');
  await b.fromPage({ type: 'dub-here', video: 'otherotherx' });
  await b.settle();
  assert.equal(await status(b), 'off', 'not dubbed: switched on per video');
  assert.equal(b.video.paused, false);
  assert.ok(near(b.video.volume, 1));
  b.tabs.get(7).location.search = `?v=${b.videoId}`;
  await b.fromPage({ type: 'dub-here', video: b.videoId });
  await b.until(async () => (await status(b)) === 'playing', 'dubbed again');
});

test('videos: switched off by the person, the video is not dubbed again', async () => {
  const b = new Bench(new FakeServer({ ready: true }));
  await on(b);
  await b.until(async () => (await status(b)) === 'playing', 'playing');
  await on(b);
  await b.until(async () => (await status(b)) === 'off', 'off');
  await b.fromPage({ type: 'dub-here', video: b.videoId });
  await b.settle();
  assert.equal(await status(b), 'off');
});

test('tabs: a reloaded tab with a dubbed video is dubbed again', async () => {
  const b = new Bench(new FakeServer({ ready: true }));
  await on(b);
  await b.until(async () => (await status(b)) === 'playing', 'playing');
  b.boot();                                          // the worker forgot everything but the storage
  b.tabs.get(7).__voiceOnDub.stop();                 // the page was reloaded
  await b.fromPage({ type: 'dub-here', video: b.videoId });
  await b.until(async () => (await status(b)) === 'playing', 'dubbed again');
});

test('tabs: a reloaded tab is dubbed again while the worker stays awake', async () => {
  const b = new Bench(new FakeServer({ ready: true }));
  await on(b);
  await b.until(async () => (await status(b)) === 'playing', 'playing');
  const v = b.addTab(7, b.videoId);                  // the same tab, a new page: no dub in it yet
  v.currentTime = 0; v.duration = 120;
  await b.fromPage({ type: 'dub-here', video: b.videoId });
  await b.until(() => b.tabs.get(7).__voiceOnDub?.info?.()?.on, 'the new page has its dub');
  await b.until(async () => (await status(b)) === 'playing', 'dubbed again');
});

test('tabs: one dub at a time: switched on in another tab, it is off in the first', async () => {
  const b = new Bench(new FakeServer({ ready: true }));
  const v2 = b.addTab(8);
  await on(b);
  await b.until(async () => (await status(b)) === 'playing', 'playing in 7');
  await on(b, 8);
  await b.until(async () => (await status(b, 8)) === 'playing', 'playing in 8');
  assert.equal(await status(b, 7), 'off');
  assert.ok(near(b.video.volume, 1), 'the first video\'s sound is back');
  assert.ok(near(v2.volume, 0.2));
});

test('focus: a hidden tab pauses its dubbed video; it stays paused when shown again', async () => {
  const b = new Bench(new FakeServer({ ready: true }));
  await on(b);
  await b.until(async () => (await status(b)) === 'playing', 'playing');
  b.setVisible(7, false);
  assert.equal(b.video.paused, true);
  b.tickPage(); await b.until(async () => (await status(b)) === 'paused', 'paused');
  b.setVisible(7, true);
  await b.settle(30); b.tickPage(); await b.settle(30);
  assert.equal(b.video.paused, true, 'the person presses play');
  b.video.play();
  assert.equal(b.video.paused, false, 'voiced: plays');
});

test('focus: a dub that gets ready while its tab is hidden does not start playing there', async () => {
  let ready = [];
  const b = new Bench(slowServer(() => ready)); watching(b);
  await on(b);
  await b.until(() => b.video.paused, 'held');
  b.setVisible(7, false);
  ready = range(0, 20);
  await b.settle(100); b.tickPage(); await b.settle(30);
  assert.equal(b.video.paused, true);
});

test('tabs: a closed tab ends its dub, the server stops its work, the tab\'s videos are forgotten', async () => {
  const s = new FakeServer({ ready: true });
  const b = new Bench(s);
  await on(b);
  await b.until(async () => (await status(b)) === 'playing', 'playing');
  await b.fire('tabRemoved', 7);
  await b.settle();
  assert.equal((await b.fromPopup({ type: 'get-state' })).dub.on, false);
  assert.deepEqual(s.cancels, ['job1'], 'the server is told');
  assert.equal((b.session.dubTabs || {})[7], undefined);
});

// 0.28 (spec «Работа останавливается, когда озвучка не нужна; озвучка запоминается за вкладкой»)
test('tabs: switched off by the person, the server stops the dub', async () => {
  const s = new FakeServer({ ready: true });
  const b = new Bench(s);
  await on(b);
  await b.until(async () => (await status(b)) === 'playing', 'playing');
  await on(b);
  await b.until(async () => (await status(b)) === 'off', 'off');
  assert.deepEqual(s.cancels, ['job1']);
});

test('tabs: another tab with the same video plays it as it is', async () => {
  const b = new Bench(new FakeServer({ ready: true }));
  const v2 = b.addTab(8, b.videoId);
  await on(b);
  await b.until(async () => (await status(b)) === 'playing', 'playing in 7');
  await b.fromPage({ type: 'dub-here', video: b.videoId }, 8);
  await b.settle();
  assert.equal(await status(b, 7), 'playing', 'the tab it was asked in keeps it');
  assert.equal(await status(b, 8), 'off');
  assert.ok(near(v2.volume, 1));
});

test('tabs: a tab the dub was taken from does not take it back when shown again', async () => {
  const s = new FakeServer({ ready: true });
  const b = new Bench(s);
  b.addTab(8);
  await on(b);
  await b.until(async () => (await status(b)) === 'playing', 'playing in 7');
  await on(b, 8);
  await b.until(async () => (await status(b, 8)) === 'playing', 'playing in 8');
  assert.deepEqual(s.cancels, ['job1'], 'the first tab\'s dub is stopped on the server');
  await b.fromPage({ type: 'dub-here', video: b.videoId });
  await b.settle();
  assert.equal(await status(b, 8), 'playing');
  assert.equal(await status(b, 7), 'off');
});

test('tabs: a page script left from before an extension reload lets go of the video', async () => {
  const b = new Bench(slowServer(range(0, 20))); watching(b);
  await on(b);
  await b.until(() => !b.video.paused, 'playing');
  await b.settle(30);
  assert.ok(near(b.video.volume, 0.2));
  const pg = b.tabs.get(7);
  pg.chrome.runtime.id = undefined;
  pg.chrome.runtime.sendMessage = () => { throw new Error('Extension context invalidated.'); };
  b.tickPage();
  assert.equal(b.video.volume, 1, 'its own sound is given back');
  b.video.seek(590); b.video.pause(); b.video.play();
  assert.equal(b.video.paused, false, 'no longer held');
});

test('tabs: a reloaded extension puts its page scripts into the YouTube pages already open', async () => {
  const b = new Bench();
  b.injected.length = 0;
  for (const f of b.installed) f({ reason: 'update' });
  await b.settle(20);
  const files = b.injected.filter(([tab]) => tab === 7).map(([, f]) => f);
  assert.ok(files[0] === 'ui.js' && files.includes('sync.js') && files.includes('dub.js') && files.includes('yt.js'), `injected: ${files}`);
});

// ---- two tools: reading pages and dubbing videos never touch each other ----------------------------------------
test('the popup reads the current selection and an empty selection preserves playback', async () => {
  const b = new Bench(undefined, {product: 'page-reader'});
  const page = b.tabs.get(7);
  let selected = 'Выбранный абзац.';
  page.getSelection = () => selected;
  page.document.documentElement = {lang: 'ru'};
  const read = () => b.fromPopup({type: 'read-selection', tabId: 7});
  const reading = await read();
  assert.equal(reading.current, selected);
  assert.equal(reading.mode, 'selection');
  await b.fromPopup({type: 'player-playing', playId: reading.playId});
  const before = b.player.length;
  selected = '';
  const after = await read();
  assert.equal(after.status, 'playing');
  assert.equal(after.playId, reading.playId);
  assert.match(after.error, /select some text/i);
  assert.equal(b.player.length, before);
  assert.equal(b.server.reads, 1);
});

test('per-language speed persists while only the current language changes playback', async () => {
  const b = new Bench(undefined, {product: 'page-reader'});
  await b.fire('menu', {menuItemId: 'read-selection', selectionText: 'Привет.'}, {id: 7});
  const before = b.player.length;
  let state = await b.fromPopup({type: 'set-rate', lang: 'en', rate: 1.6});
  assert.equal(state.rateLang, 'ru');
  assert.equal(state.rate, 1);
  assert.equal(b.player.length, before);
  state = await b.fromPopup({type: 'set-rate', rate: 1.25});
  assert.equal(state.rate, 1.25);
  assert.equal(b.player.at(-1).rate, 1.25);
  b.boot();
  state = await b.fromPopup({type: 'get-state'});
  assert.equal(state.rates.ru, 1.25);
  assert.equal(state.rates.en, 1.6);
});

test('reading a selection plays its first paragraph after prefetch succeeds', async () => {
  const b = new Bench(undefined, {product: 'page-reader'});
  await b.fire('menu', { menuItemId: 'read-selection', selectionText: 'Привет, мир.' }, { id: 7 });
  const plays = b.player.filter(m => m.type === 'play');
  assert.equal(plays.length, 1);
  assert.equal(new URL(plays[0].url).pathname, '/audio/p0');
  assert.equal((await b.fromPopup({ type: 'get-state' })).current, 'Привет, мир.');
});

test('reading paused during prefetch stays paused until the person resumes', async () => {
  const b = new Bench(undefined, {product: 'page-reader'});
  let release;
  b.server.prefetchGate = new Promise(resolve => { release = resolve; });
  const started = b.fire('menu', { menuItemId: 'read-selection', selectionText: 'Привет, мир.' }, { id: 7 });
  await b.until(() => b.server.reads === 1, 'the first paragraph was requested');
  const paused = await b.fromPopup({ type: 'toggle', tabId: 7 });
  assert.equal(paused.status, 'paused');
  release();
  await started;
  assert.equal((await b.fromPopup({ type: 'get-state' })).status, 'paused');
  assert.ok(!b.player.some(m => m.type === 'play'));
  await b.fromPopup({ type: 'toggle', tabId: 7 });
  const plays = b.player.filter(m => m.type === 'play');
  assert.equal(plays.length, 1);
  assert.equal(new URL(plays[0].url).pathname, '/audio/p0');
});

test('a missing reading voice explains the remedy and keeps response text out of the error log', async () => {
  const b = new Bench(undefined, {product: 'page-reader'});
  const original = b.server.fetch.bind(b.server);
  const detail = 'Нет английского голоса. Запустите sh install.sh --cpu. private-test-marker';
  b.server.fetch = (url, options) => new URL(url).pathname === '/prefetch'
    ? Promise.resolve({ok: false, status: 503, json: async () => ({detail})})
    : original(url, options);
  await b.fire('menu', {menuItemId: 'read-selection', selectionText: 'English.'}, {id: 7});
  const state = await b.fromPopup({type: 'get-state'});
  assert.equal(state.status, 'error');
  assert.match(state.error, /install\.sh --cpu/);
  assert.ok(b.server.logs.some(entry => entry.area === 'reading' && entry.message.includes('503')));
  assert.ok(!JSON.stringify(b.server.logs).includes('private-test-marker'));
});

for (const stale of ['success', 'error']) {
  test(`a late prefetch ${stale} cannot replace a newer reading`, async () => {
    const b = new Bench(undefined, {product: 'page-reader'});
    let resolveOld, rejectOld;
    b.server.prefetchGate = new Promise((resolve, reject) => { resolveOld = resolve; rejectOld = reject; });
    const read = text => b.fire('menu', { menuItemId: 'read-selection', selectionText: text }, { id: 7 });
    const old = read('Первый текст.');
    await b.until(() => b.server.reads === 1);
    b.server.prefetchGate = null;
    await read('Второй текст.');
    if (stale === 'success') resolveOld(); else rejectOld(new Error('old connection closed'));
    await old;
    const state = await b.fromPopup({type: 'get-state'});
    assert.equal(state.current, 'Второй текст.');
    assert.equal(state.error, '');
    assert.equal(b.player.filter(m => m.type === 'play').length, 1);
  });
}

test('player events from the previous reading cannot finish or stop the new one', async () => {
  const b = new Bench(undefined, {product: 'page-reader'});
  const read = text => b.fire('menu', { menuItemId: 'read-selection', selectionText: text }, { id: 7 });
  await read('Начало.');
  const first = b.player.find(m => m.type === 'play').playId;
  await read('Другая статья.');
  const second = b.player.filter(m => m.type === 'play').at(-1).playId;
  assert.ok(first && second && first !== second);
  await b.fromPopup({type: 'player-playing', playId: second});
  await b.fromPopup({type: 'player-error', playId: first, message: 'late error'});
  await b.fromPopup({type: 'player-ended', playId: first});
  assert.equal((await b.fromPopup({type: 'get-state'})).status, 'playing');
  await b.fromPopup({type: 'player-ended', playId: second});
  assert.equal((await b.fromPopup({type: 'get-state'})).status, 'done');
});

for (const outcome of ['partial', 'error']) {
  test(`voice failure: ${outcome} is visible and a manual retry restores playback`, async () => {
    const s = new FakeServer();
    const original = s.status.bind(s);
    s.status = (job, advance) => {
      const progress = original(job, advance);
      if (!job.body.retry && progress.state === 'ready') {
        return {...progress, state: outcome, voice_failure: outcome, skipped: [1], done: outcome === 'partial' ? 1 : 0,
          total: 2, ready: outcome === 'error' ? [] : progress.ready};
      }
      return progress;
    };
    const b = new Bench(s); watching(b);
    await on(b);
    await b.until(async () => (await b.state()).voiceFailure === outcome);
    const failed = await b.state();
    assert.equal(failed.total, 2);
    assert.equal((await b.fromPopup({type:'get-state'})).dub.voiceFailure, outcome);
    if (outcome === 'partial') {
      await b.until(() => !b.video.paused, 'play available audio');
      b.video.seek(35); b.tickPage();
      assert.equal(b.video.volume, 1, 'the original is audible where no voice was produced');
      b.video.seek(1); b.tickPage();
      assert.ok(near(b.video.volume, .2), 'the original is lowered under a voiced part');
    } else assert.ok(b.video.paused);
    await b.settle();
    assert.equal(s.prepares.length, 1, 'no infinite retries');
    await b.fromPage({type: 'dub-retry'});
    await b.until(async () => (await b.state()).status === 'playing');
    assert.equal(s.prepares.length, 2);
    assert.equal(s.prepares[1].retry, true);
    assert.equal((await b.state()).voiceFailure, '');
  });
}

test('VoiceOn ignores reading commands and does not claim the reader keyboard shortcut', async () => {
  const s = new FakeServer({ ready: true });
  const b = new Bench(s);
  await b.fire('command', 'toggle', { id: 7 });
  await b.fromPopup({ type: 'toggle', tabId: 7 });
  await b.fire('menu', { menuItemId: 'read-page' }, { id: 7 });
  await b.settle();
  assert.equal(s.prepares.length + s.checks.length, 0, 'no dub');
  assert.equal(s.reads || 0, 0, 'no reading');
  assert.equal(b.video.paused, false);
});

test('interface: reading a selection while the dub plays leaves the dub on', async () => {
  const s = new FakeServer({ ready: true });
  const b = new Bench(s);
  const reader = new Bench(s, {product: 'page-reader'});
  await on(b);
  await b.until(async () => (await status(b)) === 'playing', 'playing');
  await reader.fire('menu', { menuItemId: 'read-selection', selectionText: 'Привет, мир' }, { id: 7 });
  await reader.until(() => reader.player.some((m) => m.type === 'play'), 'reading');
  assert.equal(await status(b), 'playing', 'the dub is still on');
  assert.ok(!b.player.some((m) => m.type === 'track-stop'), 'its track was not stopped');
  await reader.fromPopup({ type: 'stop' });
  await b.settle();
  assert.equal(await status(b), 'playing', 'stopping the reading leaves the dub');
});

test('interface: switching the dub on does not stop a reading', async () => {
  const s = new FakeServer({ ready: true });
  const b = new Bench(s);
  const reader = new Bench(s, {product: 'page-reader'});
  await reader.fire('menu', { menuItemId: 'read-selection', selectionText: 'Привет' }, { id: 7 });
  await reader.until(() => reader.player.some((m) => m.type === 'play'), 'reading');
  const reading = (await reader.fromPopup({ type: 'get-state' })).status, from = reader.player.length;
  await on(b);
  await b.until(async () => (await status(b)) === 'playing', 'dub playing');
  assert.ok(!reader.player.slice(from).some((m) => m.type === 'stop'), 'the reading was not stopped');
  assert.equal((await reader.fromPopup({ type: 'get-state' })).status, reading);
});

test('interface: the popup sees the dub as a line, without controls', async () => {
  const b = new Bench(new FakeServer({ ready: true }));
  await on(b);
  await b.until(async () => (await status(b)) === 'playing', 'playing');
  const st = await b.fromPopup({ type: 'get-state' });
  assert.equal(st.dub.on, true); assert.equal(st.dub.status, 'playing'); assert.equal(st.dub.tabId, 7);
  assert.equal(st.status, undefined, 'VoiceOn exposes no reader session');
});

// ---- captions taken in the page (0.14) and the error log (0.14.1) ------------------------------------------------
const withCaptions = (b) => { b.playerResponse.captions = { playerCaptionsTracklistRenderer: { captionTracks: [
  { languageCode: 'en', kind: 'asr', name: { simpleText: 'English (auto)' } }] } }; };

function chromeBench(Translator) {
  const s = new FakeServer({ steps: ['queued', 'ready'] });
  const b = new Bench(s); withCaptions(b);
  Object.assign(b.tabs.get(7), { Translator, AbortController, AbortSignal });
  const reply = data => ({ ok: true, status: 200, json: async () => data });
  const fetch = s.fetch.bind(s);
  s.fetch = async (url, opts) => {
    const u = new URL(url), job = u.searchParams.get('job');
    if (u.pathname === '/dub/status' && !s.submitted)
      return reply({ job, state: 'awaiting_translation', translation: { provider: 'chrome',
        received: 0, lines: 1, source: 'en', target: 'ru' } });
    if (u.pathname === '/dub/lines') return reply({ job, state: 'awaiting_translation',
      received: 0, lines: [{ i: 0, text: 'hello there' }] });
    if (u.pathname === '/dub/translate') {
      s.submitted = JSON.parse(opts.body);
      return reply({ accepted: 1, remaining: 0 });
    }
    const r = await fetch(url, opts);
    if (u.pathname === '/dub/prepare' && JSON.parse(opts.body).check)
      return reply({ ...await r.json(), translator: 'chrome' });
    return r;
  };
  return b;
}

test('Chrome translates only the original captions and releases its engine', async () => {
  let closed = false;
  const b = chromeBench({ availability: async () => 'available',
    create: async ({ sourceLanguage, targetLanguage }) => ({
      translate: async text => [sourceLanguage, targetLanguage, text].join('/'),
      destroy: () => { closed = true; },
    }) });
  await on(b);
  await b.until(() => opened(b), 'translated audio');
  assert.deepEqual(b.server.submitted, { job: 'job1', lines: [{ i: 0, t: 'en/ru/hello there' }] });
  assert.equal(b.server.prepares[0].translator, 'chrome');
  assert.equal(b.server.prepares[0].captions.draft, undefined);
  assert.ok(b.timedtextAsked.every(url => !url.includes('tlang=')));
  assert.ok(closed);
});

test('a browser without Translator cancels the job and explains why', async () => {
  const b = chromeBench(undefined);
  await on(b);
  await b.until(() => /Chrome Translator is unavailable/.test(b.note()), 'unsupported pair');
  assert.deepEqual(b.server.cancels, ['job1']);
  assert.equal(b.server.submitted, undefined);
  assert.ok(!opened(b));
  await on(b);
});

test('turning off voice-over aborts Chrome and never sends a stale translation', async () => {
  let release, stopped = false;
  const b = chromeBench({ availability: async () => 'available',
    create: async () => ({ translate: () => new Promise(resolve => { release = resolve; }),
      destroy: () => { stopped = true; } }) });
  await on(b);
  await b.until(() => release, 'translation in flight');
  await on(b);
  await b.until(() => stopped, 'translator destroyed');
  release('поздний ответ');
  await b.settle(20);
  assert.equal(b.server.submitted, undefined);
  assert.ok(!opened(b));
});

test('captions: a new dub takes the captions and YouTube\'s translation from the page', async () => {
  const s = new FakeServer();
  const b = new Bench(s); withCaptions(b);
  await on(b);
  await b.until(() => s.prepares.length === 1, 'prepare');
  assert.equal(s.checks.length, 1, 'asked first whether the dub is made');
  const c = s.prepares[0].captions;
  assert.equal(c.language, 'en'); assert.equal(c.auto, true);
  assert.deepEqual(JSON.parse(JSON.stringify(c.segments)), [{ start: 1, duration: 2, text: 'hello there' }]);
  assert.equal(c.draft[0].text, 'привет');
  assert.equal(b.video.paused, true, 'the video waits meanwhile');
  assert.deepEqual(JSON.parse(JSON.stringify(b.captionsShown.at(-1))), {}, 'the captions on screen are put back');
  await b.until(async () => (await status(b)) === 'playing', 'playing');
});

test('captions: with these captions already on screen the player is made to ask YouTube for them again', async () => {
  // 0.21: the person had the English captions on; the player made no new request for the track it already showed,
  // its first request was long gone from the page's resource timings, and the dub got no captions from the page
  // ("the player did not ask YouTube for the en captions in 8 s", twice on 2026-12-08)
  const s = new FakeServer();
  const b = new Bench(s); withCaptions(b);
  b.shownTrack = { languageCode: 'en' };
  await on(b);
  await b.until(() => s.prepares.length === 1, 'prepare');
  const c = s.prepares[0].captions;
  assert.ok(c && c.segments && c.segments.length, 'the captions came from the page');
  assert.equal(c.draft[0].text, 'привет');
  assert.deepEqual(JSON.parse(JSON.stringify(b.captionsShown.at(-1))), { languageCode: 'en' }, 'the person\'s captions are back on');
});

test('the panel says whose translation is heard', async () => {
  // 0.21 («Маршруты»): YouTube's own translation, or our translator's; captions in the language to hear need none
  for (const [route, note] of [['youtube', 'Chinese, auto-generated captions · YouTube translation'], ['translator', 'Chinese, auto-generated captions · Translator not recorded'],
    ['captions', 'Chinese, auto-generated captions · No translation needed']]) {
    const s = new FakeServer({ ready: true, route });
    const b = new Bench(s);
    await on(b);
    await b.until(async () => (await b.fromPage({ type: 'get-state', tabCheck: true }, 7)).captions === note, `the note for ${route}`);
  }
});

test('source labels follow the saved manifest, including fallback, not current settings', async () => {
  for (const [by, data, label] of [
    ['chrome', {}, 'Translated by Chrome Translator'],
    ['agent', {}, 'Translated by MCP agent'],
    ['api', {provider:'local',model:'gemma'}, 'Translated by Model · gemma'],
    ['api', {provider:'claude',model:'haiku',youtube_draft:true}, 'YouTube translation revised by Claude Code · haiku'],
    ['api', {provider:'claude',youtube_draft:true,youtube_suffix:15}, 'Claude Code, then YouTube after a translation error'],
    ['youtube', {translator_failed:'private provider error'}, 'YouTube translation (translator failed)'],
    ['api', {asr:'whisper-large-v3'}, 'Whisper · Translator not recorded'],
  ]) {
    const s = new FakeServer({ready:true, route: by === 'youtube' ? 'youtube' : 'translator'});
    const fetch = s.fetch.bind(s);
    s.fetch = async (url, opts) => {
      const r = await fetch(url, opts);
      if (new URL(url).pathname !== '/dub/manifest') return r;
      const m = await r.json();
      Object.assign(m.captions, data);
      return { ...r, json: async () => ({ ...m, translated_by: by }) };
    };
    const b = new Bench(s);
    await on(b);
    await b.until(async () => (await b.state()).captions.endsWith(label), label);
    assert.ok(!(await b.state()).captions.includes('private provider error'));
    await on(b);
  }
});

test('captions: a dub made before does not ask the page for captions', async () => {
  const s = new FakeServer({ ready: true });
  const b = new Bench(s); withCaptions(b);
  await on(b);
  await b.until(async () => (await status(b)) === 'playing', 'playing');
  assert.equal(b.captionsShown.length, 0);
  assert.equal(s.prepares[0].captions, undefined);
});

test('captions: "recognise the speech" does not take captions', async () => {
  const s = new FakeServer();
  const b = new Bench(s); withCaptions(b);
  await b.fromPage({ type: 'dub-set', source: 'whisper', video: b.videoId });
  await on(b);
  await b.until(() => s.prepares.length === 1, 'prepare');
  assert.equal(s.prepares[0].captions, undefined);
});

test('captions: captions the page could not give are logged; the dub goes on without them', async () => {
  const s = new FakeServer();
  const b = new Bench(s);
  b.playerResponse.captions = { playerCaptionsTracklistRenderer: { captionTracks: [{ languageCode: 'en', kind: 'asr' }] } };
  b.captionEvents = {};
  await on(b);
  await b.until(() => s.prepares.length === 1, 'prepare');
  assert.equal(s.prepares[0].captions, undefined);
  assert.ok(s.logs.some((l) => l.area === 'captions'));
});

test('log: an error in our subtitles is logged as a subtitles error', async () => {
  const s = new FakeServer({ ready: true });
  const b = new Bench(s);
  await on(b);
  await b.until(async () => (await status(b)) === 'playing', 'playing');
  b.tabs.get(7).__voiceOnDub.setPhrases([{ start: 0, duration: 999, get text() { throw new Error('bad phrase'); } }]);
  b.video.emit('timeupdate');
  await b.settle();
  assert.ok(s.logs.some((l) => l.area === 'subs' && /bad phrase/.test(l.message)));
});

// 0.23.1 («Ручные субтитры раньше автоматических»): YouTube lists automatic tracks in about twenty languages for a
// video it has dubbed itself (Z0Ubfm9CkUo, 2026-12-09); the dub was made from «Russian (auto-generated)» though the
// author's own English captions were there
const chosen = async (captionTracks, audio, original) => {
  const s = new FakeServer();
  const b = new Bench(s);
  b.playerResponse.captions = { playerCaptionsTracklistRenderer: { captionTracks,
    audioTracks: (audio || []).map((id) => ({ audioTrackId: id })), defaultAudioTrackIndex: original } };
  for (const t of captionTracks) b.captionEvents[t.languageCode] ||= b.captionEvents.en;   // YouTube answers for every track
  await on(b);
  await b.until(() => s.prepares.length === 1, 'prepare');
  const c = s.prepares[0].captions;
  return `${c.language}${c.auto ? ' auto' : ''}`;
};
const asr = (code) => ({ languageCode: code, kind: 'asr' });

test('captions: the author\'s captions beat YouTube\'s automatic track in the language to hear', async () => {
  assert.equal(await chosen([asr('en'), { languageCode: 'en' }, asr('ar'), asr('ru'), asr('fr')],
    ['ar.10', 'ru.10', 'en-US.4', 'fr-FR.10'], 2), 'en');
});

test('captions: the author\'s captions in a regional code beat the automatic track of the plain code', async () => {
  assert.equal(await chosen([{ languageCode: 'en-US' }, asr('bn'), asr('en'), asr('fr')], ['bn.10', 'en.4', 'fr.10'], 1), 'en-US');
});

test('captions: the author\'s captions in another language beat every automatic track', async () => {
  assert.equal(await chosen([{ languageCode: 'fr' }, asr('fr'), asr('ru')], ['fr.4', 'ru.10'], 0), 'fr');
  assert.equal(await chosen([asr('en'), { languageCode: 'es' }, asr('ru')], ['en.4', 'ru.10'], 0), 'es');
});

test('captions: with automatic tracks only, the one of the speech is taken, not YouTube\'s dub in the language to hear', async () => {
  assert.equal(await chosen([asr('ar'), asr('bn'), asr('en'), asr('ru')], ['ar.10', 'bn.10', 'en.4', 'ru.10'], 2), 'en auto');
  assert.equal(await chosen([asr('ar'), asr('en'), asr('ru')], ['ar.10', 'ru.4', 'en.10'], 1), 'ru auto');   // speech in the language to hear
});

test('captions: the author\'s captions in the language to hear come first', async () => {
  assert.equal(await chosen([asr('en'), { languageCode: 'en' }, { languageCode: 'ru' }, asr('ru')], ['en.4', 'ru.10'], 0), 'ru');
});

test('dub tracks: the caption tracks of the video come from the page\'s player', async () => {
  const b = new Bench();
  b.playerResponse.captions = { playerCaptionsTracklistRenderer: { captionTracks: [
    { languageCode: 'zh', name: { simpleText: 'Chinese' }, kind: 'asr' }, { languageCode: 'en', name: { runs: [{ text: 'English' }] } }] } };
  const r = await b.fromPage({ type: 'dub-tracks' });
  assert.equal(r.video, b.videoId);
  assert.deepEqual(JSON.parse(JSON.stringify(r.tracks)), [{ code: 'zh', name: 'Chinese', auto: true }, { code: 'en', name: 'English', auto: false }]);
});

// ---- the whole track (docs/spec/video-dub.md, «Целая дорожка», 0.19): voiced whole, then played as one file -------
test('whole: the video waits with the voiced share until the whole dub is made, then plays one track', async () => {
  const s = new FakeServer({ steps: ['queued', 'voicing', 'voicing', 'voicing', 'mixing', 'ready'] }); s.whole = true;
  const b = new Bench(s); watching(b, 40);
  await on(b);
  await b.until(() => b.video.paused, 'held');
  await b.until(() => /Generating speech: \d+%/.test(b.note()), `the share voiced: "${b.note()}"`);
  await b.until(() => !b.video.paused, 'plays once the whole dub is made');
  assert.equal(b.note(), '');
  assert.ok(!opened(b), 'no pieces');
  const w = b.player.find((m) => m.type === 'track-whole');
  assert.match(w.url, /\/dub\/track\?job=job1$/);
  assert.equal(w.pos, 40, 'from the playhead');
});

test('whole: a dub made before plays at once as one track', async () => {
  const s = new FakeServer({ ready: true }); s.whole = true;
  const b = new Bench(s); watching(b, 0);
  await on(b);
  await b.until(async () => (await status(b)) === 'playing', 'playing');
  assert.ok(b.player.some((m) => m.type === 'track-whole') && !opened(b));
});

// ---- settings ---------------------------------------------------------------------------------------------------
test('settings: the gear in the panel opens the extension window, or a window of its own when Chrome will not', async () => {
  const b = new Bench(new FakeServer());
  await b.fromPage({ type: 'open-settings' });
  assert.deepEqual(b.popups, ['popup']);
  b.noPopup = true;
  await b.fromPage({ type: 'open-settings' });
  assert.deepEqual(b.popups, ['popup', 'chrome-extension://ext/popup.html#settings']);
  assert.deepEqual(b.popupTargets, [[7, 'popup.html#settings'], [7, 'popup.html'],
                                    [7, 'popup.html#settings'], [7, 'popup.html']]);
});

// ---- Shorts (docs/spec/video-dub.md, «Shorts», 0.26) -------------------------------------------------------
test('shorts: a Short is dubbed from its own player: its captions, its video, its id', async () => {
  const s = new FakeServer();
  const b = new Bench(s, { shorts: true }); withCaptions(b);
  await on(b);
  await b.until(() => s.prepares.length === 1, 'prepare');
  assert.equal(s.prepares[0].video, b.videoId, 'the id from /shorts/<id>');
  assert.equal(s.prepares[0].captions?.segments?.[0]?.text, 'hello there', 'captions from #shorts-player');
  assert.equal(b.video.paused, true, 'the Short itself waits, not the hidden player\'s video');
  await b.until(async () => (await status(b)) === 'playing', 'playing');
  assert.equal(b.video.paused, false);
});

// ---- 0.29: the captions copied to the clipboard ------------------------------------------------------------------
test('copy: the panel gets the captions the dub would take, as plain text, without the dub or YouTube\'s translation', async () => {
  const s = new FakeServer();
  const b = new Bench(s); withCaptions(b);
  const got = await b.fromPage({ type: 'dub-copy' });
  assert.deepEqual(JSON.parse(JSON.stringify(got)), { language: 'en', auto: true, words: 2, text: 'hello there' });
  assert.equal(s.prepares.length, 0, 'no dub is asked for');
  assert.ok(b.timedtextAsked.every((u) => !new URL(u).searchParams.get('tlang')), 'YouTube\'s translation is not asked for');
  assert.deepEqual(JSON.parse(JSON.stringify(b.captionsShown.at(-1))), {}, 'the captions on screen are put back');
});

test('copy: an earlier request of the track in the page is not taken for the new one (its token has run out)', async () => {
  // 2026-12-11, Ali: «нет субтитров» on a video with en-US captions; the error log: "YouTube gave no en-US captions to
  // the page". The page had asked for the track before; its address was taken before the player asked again.
  const s = new FakeServer();
  const b = new Bench(s); withCaptions(b);
  b.resources[10] = `https://www.youtube.com/api/timedtext?v=${b.videoId}&lang=en&pot=OLD&fmt=srv3`;
  b.lateRequest = true;
  const got = await b.fromPage({ type: 'dub-copy' });
  assert.equal(got.text, 'hello there');
});

test('copy: captions that could not be had are not called missing', async () => {
  const s = new FakeServer();
  const b = new Bench(s); withCaptions(b);
  b.captionEvents = {};
  const got = await b.fromPage({ type: 'dub-copy' });
  assert.equal(got.none, undefined);
  assert.match(got.error, /en/);
});

test('copy: a video without captions says so', async () => {
  const b = new Bench(new FakeServer());
  assert.deepEqual(JSON.parse(JSON.stringify(await b.fromPage({ type: 'dub-copy' }))), { none: true });
});

test('a measured fast server releases the first 30s piece, but waits for two at double speed', async () => {
  for (const rate of [1,2]) {
    let ready = [];
    const s = slowServer(() => ready);
    const old = s.status.bind(s);
    s.status = (...args) => ({...old(...args),voice_cost:0.2});
    const b = new Bench(s);
    watching(b);
    b.video.playbackRate=rate;
    await on(b);
    await b.until(() => b.video.paused, 'held before the first piece');
    ready=[0];
    if (rate===2) {
      await b.until(() => /0:30 of 1:00 ready/.test(b.note()), 'double speed reserve');
      assert.equal(b.video.paused,true);
      ready=[0,1];
    }
    await b.until(() => !b.video.paused, 'adaptive release');
    assert.equal(await status(b),'playing');
    await on(b);
  }
});

for (const captions of [true,false]) test('YouTube choices limit page requests, captions=' + captions, async () => {
  const s = new FakeServer({steps:['queued','ready']});
  const b = new Bench(s); withCaptions(b);
  const fetch = s.fetch.bind(s);
  s.fetch = async (url, opts) => {
    const r = await fetch(url, opts);
    if (new URL(url).pathname !== '/dub/prepare' || !JSON.parse(opts.body).check) return r;
    const data = await r.json();
    return {ok:true,status:200,json:async () => ({...data,youtube_captions:captions,youtube_translate:false})};
  };
  await on(b);
  await b.until(() => opened(b), 'audio');
  assert.equal(!!s.prepares[0].captions,captions);
  assert.ok(!b.timedtextAsked.some(url => url.includes('tlang=')));
  if (!captions) assert.equal(b.timedtextAsked.length,0);
});
