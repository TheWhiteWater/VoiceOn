import assert from 'node:assert/strict';
import test from 'node:test';
import {eventually, launchVoiceOn, sampleWav, withExtensionDocument} from './ui-browser.mjs';

test('stopping a segmented dub releases its media source, buffered holds and late downloads', async t => {
  const {api, context, base} = await launchVoiceOn(t);
  const worker = context.serviceWorkers()[0];
  await worker.evaluate(() => chrome.offscreen.createDocument({
    url: 'offscreen.html', reasons: ['AUDIO_PLAYBACK'], justification: 'Test the real dub player',
  }));
  const send = msg => worker.evaluate(m => chrome.runtime.sendMessage({to: 'player', ...m}), msg);
  let release;
  const pending = new Promise(resolve => { release = resolve; });
  const wave = sampleWav(0.25);
  api.handleRequest = async ({url, response}) => {
    if (url.pathname !== '/dub/piece') return false;
    if (url.searchParams.has('hold')) {
      response.writeHead(200, {'Content-Type': 'audio/wav', 'Content-Length': wave.length});
      response.write(wave.subarray(0, 44));
      if (url.searchParams.get('i') === '1') await pending;
      response.end(wave.subarray(44));
    } else {
      await pending;
      response.writeHead(404);
      response.end();
    }
    return true;
  };
  try {
    await withExtensionDocument(context, base + 'offscreen.html', async read => {
      await read(`window.liveAudioURLs = new Map();
        const create = URL.createObjectURL.bind(URL), revoke = URL.revokeObjectURL.bind(URL);
        URL.createObjectURL = value => { const url = create(value); liveAudioURLs.set(url, value.constructor.name); return url; };
        URL.revokeObjectURL = url => { liveAudioURLs.delete(url); revoke(url); };
        const blob = Response.prototype.blob;
        Response.prototype.blob = async function () {
          if (!this.url.includes('i=1&hold=1')) return blob.call(this);
          window.readingLateHold = true;
          const value = await blob.call(this);
          window.receivedLateHold = true;
          return value;
        };`);
      await send({type: 'track-open', base: 'http://127.0.0.1:3610/dub/piece?job=review'});
      await send({type: 'track-more', edges: [0, 3, 6], ready: [0, 1], holds: {0: 0.25, 1: 0.25}});
      await eventually(() => read("window.readingLateHold && [...liveAudioURLs.values()].includes('Blob')"),
        'The player never loaded the first hold or requested the second one');
      await send({type: 'track-stop'});
      release();
      await eventually(() => read('window.receivedLateHold'), 'The delayed response never finished');
      assert.deepEqual(await read('[...liveAudioURLs.values()]'), [], 'Stopped film still owns audio resources');
    });
  } finally { release(); }
});
