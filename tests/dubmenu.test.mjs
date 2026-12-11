// node --test tests/dubmenu.test.mjs — what the panel at the player button offers (extension/dubmenu.js)
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const ctx = {};
vm.runInNewContext(readFileSync(new URL('../extension/dubmenu.js', import.meta.url), 'utf8'), ctx);
const M = ctx.VoiceOnMenu;

test('voices get Russian names, unknown ones stay as they are', () => {
  assert.equal(M.voiceName('omnivoice:female, middle-aged'), 'Женский, средних лет');
  assert.equal(M.voiceName('omnivoice:male, low pitch'), 'Мужской, низкий');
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
  assert.equal(opts[0].label, 'Авто');
});

test('automatic captions are marked', () => {
  const opts = M.sourceOptions([{ code: 'zh', name: 'Chinese (auto-generated)', auto: true }]);
  assert.equal(opts[1].label, 'Chinese (auto-generated)');
  assert.equal(M.sourceOptions([{ code: 'ru', name: 'Russian', auto: true }])[1].label, 'Russian, автосубтитры');
});

test('the label of a choice, also for a track the list no longer has', () => {
  const tracks = [{ code: 'en', name: 'English', auto: false }];
  assert.equal(M.sourceLabel('', tracks), 'Авто');
  assert.equal(M.sourceLabel('whisper', tracks), 'Распознать речь');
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
