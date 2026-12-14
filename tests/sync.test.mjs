// node --test tests/  : the dub track's sync rule (extension/sync.js)
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const ctx = {}; vm.createContext(ctx);
vm.runInContext(readFileSync(new URL('../extension/sync.js', import.meta.url), 'utf8'), ctx);
const plan = ctx.syncPlan;

test('a report is aged by its time in transit', () => {
  const p = plan({ audioT: 10.2, t: 10, rate: 1, sent: 1000, now: 1200 });
  assert.equal(p.seek, null);
  assert.equal(p.rate, 1);                        // video is now at 10.2: in step
});
test('a small lag is closed by playing slightly faster, not by a jump', () => {
  const p = plan({ audioT: 9.8, t: 10, rate: 1, sent: 0, now: 0 });
  assert.equal(p.seek, null);
  assert.ok(p.rate > 1 && p.rate <= 1.08);
});
test('a small lead is closed by playing slightly slower', () => {
  const p = plan({ audioT: 10.2, t: 10, rate: 1.5, sent: 0, now: 0 });
  assert.ok(p.rate < 1.5 && p.rate >= 1.5 * 0.92);
});
test('a big gap (seek in the video) moves the track', () => {
  const p = plan({ audioT: 3, t: 60, rate: 1, sent: 0, now: 0 });
  assert.ok(Math.abs(p.seek - 60) < 0.2);
  assert.equal(p.rate, 1);
});
test('paused video: no ageing', () => {
  const p = plan({ audioT: 9, t: 10, rate: 1, sent: 0, now: 5000, paused: true });
  assert.ok(Math.abs(p.seek - 10) < 0.2);
});
test('in step within 40 ms: plain video rate', () => {
  assert.equal(plan({ audioT: 10.03, t: 10, rate: 2, sent: 0, now: 0 }).rate, 2);
});

// version 6: pieces run from edge to edge; any of them may be ready, in any order
const E = (n, p = 30) => Array.from({ length: n + 1 }, (_, k) => k * p);
// version 7: the video plays only with 3 minutes voiced in one stretch from the playhead (or up to the end of speech)
const gate = ctx.dubGate;
test('the video goes on only with three minutes voiced from the playhead', () => {
  assert.equal(gate({ edges: E(10), ready: [0, 1, 2, 3, 4], t: 0 }).ok, false, '2:30 is not enough');
  const g = gate({ edges: E(10), ready: [0, 1, 2, 3, 4, 5], t: 0 });
  assert.equal(g.ok, true); assert.equal(g.ahead, 180); assert.equal(g.need, 180);
  assert.equal(gate({ edges: E(10), ready: [0, 1, 2, 3, 4, 5], t: 10 }).ok, false, 'from 0:10 only 2:50');
});
test('the three minutes are counted from the playhead, in one stretch', () => {
  assert.equal(gate({ edges: E(20), ready: [5, 6, 7, 8, 9, 10], t: 150 }).ok, true);
  const g = gate({ edges: E(20), ready: [1, 2, 4, 5, 6, 7, 8], t: 30 });
  assert.equal(g.ok, false, 'a hole at 1:30-2:00'); assert.equal(g.ahead, 60);
});
test('near the end of speech what is left is enough; after it there is nothing to wait for', () => {
  const g = gate({ edges: E(10), ready: [8, 9], t: 250 });
  assert.equal(g.ok, true); assert.equal(g.need, 50);
  assert.equal(gate({ edges: E(10), ready: [], t: 400 }).ok, true);
  assert.equal(gate({ edges: E(2), ready: [], t: 0, final: true }).ok, true);
  assert.equal(gate({ edges: [], ready: [], t: 0 }).ok, false, 'nothing known yet: wait');
});
test('the piece under the playhead tells whether it may go on playing', () => {
  assert.equal(gate({ edges: E(10), ready: [0], t: 20 }).here, true);
  assert.equal(gate({ edges: E(10), ready: [0], t: 31 }).here, false);
  assert.equal(gate({ edges: E(10), ready: [], t: 999 }).here, true, 'after the speech');
});
test('pieces of any length are found by time', () => {
  assert.equal(ctx.pieceAt([0, 31, 95, 100], 40), 1);
  assert.equal(ctx.pieceAt([0, 31, 95, 100], 0), 0);
  assert.equal(ctx.pieceAt([0, 31, 95, 100], 200), -1);
});

const win = ctx.pieceWindow;
const all = (n) => [...Array(n).keys()];
test('from the start only the pieces just ahead are loaded, in order', () => {
  assert.deepEqual([...win({ pos: 0, edges: E(40), ready: all(40), have: [] }).append], [0, 1, 2, 3, 4, 5]);
});
test('played pieces are let go and the next ones loaded as the video goes on', () => {
  const w = win({ pos: 100, edges: E(40), ready: all(40), have: [0, 1, 2, 3, 4, 5] });
  assert.deepEqual([...w.drop], [0, 1]);
  assert.deepEqual([...w.append], [6, 7, 8]);
});
test('a seek far ahead loads that place first and lets the old place go', () => {
  const w = win({ pos: 600, edges: E(40), ready: all(40), have: [0, 1, 2] });
  assert.deepEqual([...w.append], [20, 21, 22, 23, 24, 25]);
  assert.deepEqual([...w.drop], [0, 1, 2]);
});
test('only pieces that are ready are asked for', () => {
  assert.deepEqual([...win({ pos: 0, edges: E(40), ready: [0, 1, 4], have: [] }).append], [0, 1, 4]);
});
test('a long piece of silence counts by its time, not its number', () => {
  const w = win({ pos: 10, edges: [0, 30, 400, 430], ready: [0, 1, 2], have: [] });
  assert.deepEqual([...w.append], [0, 1]);
});
test('a long piece ahead waits until its end is near enough (0.18: pieces up to 75 s, ~12 MB held)', () => {
  const edges = [0, 30, 60, 90, 120, 195, 225];          // piece 4 runs 120-195
  assert.deepEqual([...win({ pos: 0, edges, ready: [0, 1, 2, 3, 4, 5], have: [] }).append], [0, 1, 2, 3]);
  assert.deepEqual([...win({ pos: 20, edges, ready: [0, 1, 2, 3, 4, 5], have: [] }).append], [0, 1, 2, 3, 4]);
  assert.deepEqual([...win({ pos: 0, edges, ready: [0, 1, 2, 3, 4, 5], have: [0, 1, 2, 3, 4] }).drop], [4]);
});

// ---- Shorts (docs/spec/video-dub.md, «Shorts», 0.26) -------------------------------------------------------
test('shorts: the page player is the Shorts player on a Short and the usual one elsewhere', () => {
  assert.equal(ctx.ytPlayerId('/shorts/uG7D1smUNOw'), 'shorts-player');
  assert.equal(ctx.ytPlayerId('/watch'), 'movie_player');
  assert.equal(ctx.ytPlayerId('/embed/abc'), 'movie_player');
});

test('shorts: the video id comes from ?v= or from /shorts/<id>', () => {
  assert.equal(ctx.ytVideoId({ pathname: '/shorts/uG7D1smUNOw', search: '' }), 'uG7D1smUNOw');
  assert.equal(ctx.ytVideoId({ pathname: '/watch', search: '?v=ITKn1lpFsUk&t=10' }), 'ITKn1lpFsUk');
  assert.equal(ctx.ytVideoId({ pathname: '/embed/kLtOG3yK_Z4', search: '' }), 'kLtOG3yK_Z4');
  assert.equal(ctx.ytVideoId({ pathname: '/feed/subscriptions', search: '' }), '');
});

test('the measured generation cost and playback rate adapt the contiguous reserve', () => {
  const first = {edges:E(20), ready:[0], t:0, cost:.2};
  assert.equal(gate(first).ok, true);
  assert.equal(gate(first).need, 18);
  assert.equal(gate({...first,t:20}).ok, false);
  assert.equal(gate({...first,rate:2}).need, 60);
  assert.equal(gate({...first,rate:2,ready:[0,2]}).ok, false);
  assert.equal(gate({...first,rate:2,ready:[0,1]}).ok, true);
  for (const cost of [.8, Infinity, NaN, null, 0, -1]) assert.equal(gate({...first,cost}).need,180);
  assert.equal(gate({...first, cost:.45, rate:2}).need,180);
  assert.equal(gate({...first, t:590, ready:[19]}).ok,true);
});
