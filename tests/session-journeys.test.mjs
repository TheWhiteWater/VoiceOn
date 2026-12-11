// Chrome command, tab and worker events around the production service worker.
// The browser suites separately exercise the actual popup, content scripts and media elements.
import assert from 'node:assert/strict';
import test from 'node:test';
import { Bench, FakeServer } from './harness.mjs';

const articleTab = 11, videoTab = 7;
const readState = bench => bench.fromPopup({ type: 'get-state' });

test('an old video-mode session keeps its preferences and opens a fresh reader', async () => {
  const bench = new Bench();
  await readState(bench);
  const voice = 'omnivoice:female, middle-aged';
  Object.assign(bench.local, { rate: 1.4, volume: 0.6, lang: 'en', voices: { en: voice, ru: 'xenia' } });
  bench.session.state = { mode: 'video', status: 'playing', title: 'Old film', ids: ['old'], paragraphs: ['Old text'],
    dubSource: { video: bench.videoId, source: 'whisper' } };
  bench.boot();

  const reader = await readState(bench);
  assert.equal(reader.status, 'idle');
  assert.equal(reader.count, 0);
  assert.equal(reader.rate, 1.4);
  const panel = await bench.state();
  assert.equal(panel.dubLang, 'en');
  assert.equal(panel.volume, 0.6);
  assert.equal(panel.voices.en, voice);
  assert.equal(panel.voices.ru, undefined);
  assert.equal(panel.dubSource.source, 'whisper');
});

test('a flat paused session survives a preference change and another worker wake', async () => {
  const bench = new Bench();
  await readState(bench);
  bench.session.state = { status: 'paused', mode: 'selection', tabId: articleTab, title: 'Saved article',
    ids: ['a', 'b'], paragraphs: ['Один.', 'Два.'], langs: ['ru', 'ru'], index: 1, offset: 3,
    dubSource: { video: bench.videoId, source: 'en' } };
  bench.boot();
  const first = await readState(bench);
  assert.equal(first.current, 'Два.');
  await bench.fromPopup({ type: 'set-rate', lang: 'ru', rate: 1.3 });
  assert.equal(bench.session.state.rates.ru, 1.3);
  assert.equal(bench.session.state.dubSource.video, bench.videoId);
  assert.equal(bench.session.state.paragraphs[1], 'Два.');
  bench.boot();
  const restored = await readState(bench);
  assert.equal(restored.status, 'paused');
  assert.equal(restored.offset, 3);
  assert.equal(restored.rate, 1.3);
  assert.equal((await bench.state()).dubSource.source, 'en');
  assert.equal(bench.player.some(m => m.type === 'play'), false);
});

async function listenToSelection(bench, text) {
  const page = bench.tabs.get(articleTab);
  page.document.documentElement = { lang: 'ru' };
  page.getSelection = () => text;
  await bench.fire('command', 'read-selection', { id: articleTab });
  const state = await readState(bench);
  assert.equal(state.mode, 'selection');
  assert.ok(state.playId);
  assert.ok(bench.player.some(message => message.type === 'play' && message.playId === state.playId));
  await bench.fromPopup({ type: 'player-playing', playId: state.playId });
  return readState(bench);
}

async function listenToBoth(bench) {
  bench.addTab(articleTab);
  const reading = await listenToSelection(bench, 'Выбранный отрывок из статьи.');
  await bench.fromPage({ type: 'dub-switch' }, videoTab);
  await bench.until(async () => (await bench.state(videoTab)).status === 'playing', 'Dub did not start');
  return reading;
}

test('K01 the reading shortcut in another tab pauses and resumes the original selection', async () => {
  const bench = new Bench();
  bench.addTab(articleTab);
  const first = await listenToSelection(bench, 'Первый абзац.\nВторой абзац.');
  assert.equal(first.count, 2);
  await bench.fire('command', 'toggle', { id: videoTab });
  assert.equal((await readState(bench)).status, 'paused');
  await bench.fire('command', 'toggle', { id: videoTab });
  const resumed = await readState(bench);
  assert.equal(resumed.status, 'playing');
  assert.equal(resumed.playId, first.playId);
  assert.equal(resumed.tabId, articleTab);
  assert.equal(bench.server.reads, 1);
});

test('K02 the context menu reads Chrome’s fallback selection if the frame cannot be inspected', async () => {
  const bench = new Bench();
  bench.addTab(articleTab);
  const page = bench.tabs.get(articleTab);
  page.getSelection = () => { throw new Error('Frame no longer accessible'); };
  await bench.fire('menu', { menuItemId: 'read-selection', frameId: 8, selectionText: 'Первая строка.\n\nВторая строка.' }, { id: articleTab });
  const first = await readState(bench);
  assert.equal(first.current, 'Первая строка.');
  assert.equal(first.count, 2);
  assert.equal(first.tabId, articleTab);
  await bench.fromPopup({ type: 'player-ended', playId: first.playId });
  const second = await readState(bench);
  assert.equal(second.current, 'Вторая строка.');
  assert.ok(bench.player.some(m => m.type === 'play' && m.playId === second.playId));
});

test('K03 closing the article stops reading and leaves the active video dub playing', async () => {
  const bench = new Bench(new FakeServer({ ready: true }));
  await listenToBoth(bench);
  const before = bench.player.length;
  await bench.fire('tabRemoved', articleTab);
  assert.equal((await readState(bench)).status, 'idle');
  assert.equal((await bench.state(videoTab)).status, 'playing');
  assert.ok(bench.player.slice(before).some(m => m.type === 'stop'));
  assert.ok(!bench.player.slice(before).some(m => m.type === 'track-stop'));
});

test('K04 closing the dubbed video stops its track and preserves reading in another tab', async () => {
  const bench = new Bench(new FakeServer({ ready: true }));
  const first = await listenToBoth(bench);
  const before = bench.player.length;
  await bench.fire('tabRemoved', videoTab);
  await bench.until(() => bench.player.slice(before).some(m => m.type === 'track-stop'), 'Dub did not stop');
  const state = await readState(bench);
  assert.equal(state.status, 'playing');
  assert.equal(state.playId, first.playId);
  assert.equal((await bench.state(videoTab)).on, false);
  assert.ok(!bench.player.slice(before).some(m => m.type === 'stop'));
});

test('K05 closing an unrelated tab preserves both independent audio sessions', async () => {
  const bench = new Bench(new FakeServer({ ready: true }));
  const reading = await listenToBoth(bench);
  bench.addTab(19);
  const before = bench.player.length;
  await bench.fire('tabRemoved', 19);
  assert.equal((await readState(bench)).playId, reading.playId);
  assert.equal((await readState(bench)).status, 'playing');
  assert.equal((await bench.state(videoTab)).status, 'playing');
  assert.ok(!bench.player.slice(before).some(m => ['stop', 'track-stop'].includes(m.type)));
});

test('K06 a worker waking after a pause resumes the same paragraph without preparing it again', async () => {
  const bench = new Bench();
  bench.addTab(articleTab);
  await listenToSelection(bench, 'Один.\nДва.');
  const second = await bench.fromPopup({ type: 'next' });
  await bench.fromPopup({ type: 'player-playing', playId: second.playId });
  await bench.fire('command', 'toggle', { id: articleTab });
  bench.boot();
  const restored = await readState(bench);
  assert.equal(restored.status, 'paused');
  assert.equal(restored.current, 'Два.');
  await bench.fire('command', 'toggle', { id: articleTab });
  const resumed = await readState(bench);
  assert.equal(resumed.playId, second.playId);
  assert.equal(resumed.status, 'playing');
  assert.equal(bench.server.reads, 1);
});

test('K07 a pending selection cannot start speaking after its source tab has closed', async () => {
  const bench = new Bench();
  bench.addTab(articleTab);
  let release;
  bench.server.prefetchGate = new Promise(resolve => { release = resolve; });
  const start = bench.fire('menu', { menuItemId: 'read-selection', selectionText: 'Закрываю страницу.' }, { id: articleTab });
  try {
    await bench.until(() => bench.server.reads === 1, 'The selection never reached the server');
    await bench.fire('tabRemoved', articleTab);
    assert.equal((await readState(bench)).status, 'idle');
  } finally {
    release();
    await start;
  }
  assert.equal((await readState(bench)).status, 'idle');
  assert.ok(!bench.player.some(m => m.type === 'play'));
});


test('upgrading and switching the interface preserves the article and speech preferences', async () => {
  const bench = new Bench();
  await readState(bench);
  bench.local.uiLanguage = 'invalid';
  bench.local.lang = 'en';
  bench.local.dubLang = 'zh';
  bench.session.state = { status: 'partial', mode: 'page', title: 'Дочитано до конца.',
    ids: ['a', 'b'], paragraphs: ['Выделенный текст', 'Second.'], completed: [0],
    result: 'Чтение завершено. Пропущено из-за ошибки: 1 из 2.', failed: { 1: 'сервер не отдал звук (HTTP 503)' } };
  bench.boot();
  const upgraded = await readState(bench);
  assert.equal(upgraded.uiLanguage, 'en');
  assert.match(upgraded.result, /Skipped 1 of 2/);
  assert.equal(upgraded.title, 'Дочитано до конца.');
  assert.equal(upgraded.current, 'Выделенный текст');
  const ru = await bench.fromPopup({ type: 'set-ui-language', language: 'ru' });
  assert.equal(ru.result, 'Чтение завершено. Пропущено из-за ошибки: 1 из 2.');
  assert.equal(ru.lang, 'en');
  assert.equal(ru.dubLang, 'zh');
  assert.equal(bench.menus['read-selection'], 'Озвучить выделенное');
  assert.match(bench.actionTitle, /прочитать/);
  const invalid = await bench.fromPopup({ type: 'set-ui-language', language: 'fr' });
  assert.equal(invalid.uiLanguage, 'ru');
  bench.actionTitle = '';
  bench.boot();
  await bench.fire('startup');
  assert.equal(bench.actionTitle, 'VoiceOn: прочитать страницу');
  assert.equal((await readState(bench)).uiLanguage, 'ru');
});
