// node --test tests/dubmenu.test.mjs — what the panel at the player button offers (extension/dubmenu.js)
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const ctx = vm.createContext({});
for (const script of ['ui.js', 'dubmenu.js']) {
  vm.runInContext(readFileSync(new URL('../extension/' + script, import.meta.url), 'utf8'), ctx);
}
const M = ctx.VoiceOnMenu;

test('voices get English names by default, unknown ones stay as they are', () => {
  assert.equal(M.voiceName('omnivoice:female, middle-aged'), 'Female, middle-aged');
  assert.equal(M.voiceName('omnivoice:male, low pitch'), 'Male, low pitch');
  assert.equal(M.voiceName('omnivoice:child, whisper'), 'child, whisper');
});

test('sources: auto first, recognition last, one entry per language, manual captions over automatic ones', () => {
  const opts = M.sourceOptions([
    { code: 'en', name: 'English (auto-generated)', auto: true },
    { code: 'en', name: 'English', auto: false },
    { code: 'zh-Hans', name: 'Chinese (Simplified)', auto: false },
  ]);
  assert.deepEqual([...opts.map((o) => o.value)], ['', 'en', 'zh-Hans', 'whisper']);
  assert.equal(opts[1].label, 'English');
  assert.equal(opts[0].label, 'Auto');
});

test('automatic captions are marked', () => {
  const opts = M.sourceOptions([{ code: 'zh', name: 'Chinese (auto-generated)', auto: true }]);
  assert.equal(opts[1].label, 'Chinese, auto-generated captions');
  assert.equal(M.sourceOptions([{ code: 'ru', name: 'Russian', auto: true }])[1].label, 'Russian, auto-generated captions');
});

test('the label of a choice, also for a track the list no longer has', () => {
  const tracks = [{ code: 'en', name: 'English', auto: false }];
  assert.equal(M.sourceLabel('', tracks), 'Auto');
  assert.equal(M.sourceLabel('whisper', tracks), 'Recognize speech');
  assert.equal(M.sourceLabel('en', tracks), 'English');
  assert.equal(M.sourceLabel('de', tracks), 'de');
});


test('0.29: copied captions are plain text, a new line after a pause of 2 s or more', () => {
  const text = M.captionsText([
    { start: 0, duration: 2, text: 'so today we' },
    { start: 2, duration: 1.5, text: 'look at caching' },
    { start: 5.5, duration: 2, text: 'first the problem' },   // 2 s after the previous line ended
    { start: 7.6, duration: 1, text: '' },
    { start: 7.6, duration: 1, text: 'it is slow' },
  ]);
  assert.equal(text, 'so today we look at caching\nfirst the problem it is slow');
});

test('0.29: overlapping automatic caption lines are not taken for a pause', () => {
  assert.equal(M.captionsText([{ start: 0, duration: 4, text: 'a b' }, { start: 2, duration: 4, text: 'c d' }]), 'a b c d');
});

test('explicit Russian and fallback locales format controls and word counts', () => {
  const ui = ctx.VoiceOnUI;
  try {
    ui.setLanguage('ru');
    assert.equal(M.voiceName('omnivoice:male, low pitch'), 'Мужской, низкий');
    assert.equal(M.sourceLabel('', []), 'Авто');
    assert.equal(M.trackName('en', 'English (auto-generated)', true), 'Английский, автосубтитры');
    assert.equal(M.trackName('de', 'German', false), 'немецкий');
    assert.deepEqual([1, 2, 11, 21].map(ui.wordCount), ['1 слово', '2 слова', '11 слов', '21 слово']);
    ui.setLanguage('en');
    assert.equal(M.trackName('en', 'Английский (созданы автоматически)', true), 'English, auto-generated captions');
    for (const invalid of [undefined, '', 'de', 'constructor']) {
      assert.equal(ui.setLanguage(invalid), 'en');
      assert.equal(ui.wordCount(1), '1 word');
      assert.equal(ui.wordCount(21), '21 words');
    }
  } finally { ui.setLanguage('en'); }
});
