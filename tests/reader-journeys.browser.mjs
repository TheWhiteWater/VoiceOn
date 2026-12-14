// Real toolbar, content script and offscreen audio. Only article HTML and the local speech API are fixtures.
import test from 'node:test';
import assert from 'node:assert/strict';
import {eventually, launchVoiceOn, sampleWav, withExtensionDocument, withReaderPopup} from './ui-browser.mjs';

const heading = 'The island';
const paragraphs = [
  'Birds on the small island gather in the trees at night.',
  'The keeper lights the lamp before the ferry leaves.',
  'The evening train crosses the old bridge before sunset.',
];
const prose = paragraphs.map(text => `<p>${text}</p>`).join('');

async function articleURL(context, slug, title = heading, body = prose) {
  const url = 'http://127.0.0.1:3610/articles/' + slug;
  await context.route(url, route => route.fulfill({
    contentType: 'text/html; charset=utf-8',
    body: `<!doctype html><html lang="en"><title>${title}</title><main><article><h1>${title}</h1>${body}</article></main></html>`,
  }));
  return url;
}

async function openArticle(t, {seconds = 30, title = heading, body = prose} = {}) {
  const {api, context, base} = await launchVoiceOn(t, {product: 'page-reader'});
  api.audio = sampleWav(seconds);
  const page = await context.newPage();
  await page.goto(await articleURL(context, 'first', title, body));
  await page.bringToFront();
  const popup = inspect => withReaderPopup(context, base, inspect);
  const audio = inspect => withExtensionDocument(context, base + 'offscreen.html', inspect);
  return {api, context, page, popup, audio};
}

const click = (read, selector) => read(`document.querySelector(${JSON.stringify(selector)}).click()`);
const status = (read, value) => eventually(
  () => read(`document.body.dataset.status === ${JSON.stringify(value)}`), 'Reader did not reach ' + value);
const start = async read => {
  await click(read, '#play');
  await status(read, 'playing');
};

test('a synthesis failure keeps the paragraph text out of browser and service diagnostics', async t => {
  const {api, context, popup} = await openArticle(t);
  const logs = [];
  api.handleRequest = async ({url, body, json}) => {
    if (url.pathname === '/audio/1') {
      json(500, {detail: 'Cannot voice ' + paragraphs[0]});
    } else if (url.pathname === '/log') {
      logs.push(body);
      json(200, {});
    } else return false;
    return true;
  };
  await popup(async read => {
    await start(read);
    await click(read, '#next');
    await eventually(() => logs.some(l => l.area === 'reading'), 'No synthesis diagnostic was recorded');
    const stored = await eventually(async () => {
      const {errors} = await context.serviceWorkers()[0].evaluate(() => chrome.storage.local.get('errors'));
      return errors?.some(l => l.area === 'reading') && errors;
    }, 'Browser did not retain the diagnostic');
    for (const entries of [logs, stored]) {
      assert.ok(entries.some(l => l.area === 'reading' && l.message.includes('500')));
      assert.ok(!JSON.stringify(entries).includes(paragraphs[0]), 'Reading text was written into diagnostics');
    }
  });
});

test('Next silences the old paragraph while the next paragraph is still loading', async t => {
  const {api, popup, audio} = await openArticle(t);
  let unblock;
  const pending = new Promise(resolve => { unblock = resolve; });
  api.handleRequest = async ({url}) => {
    if (url.pathname === '/audio/1') await pending;
    return false;
  };
  try {
    await popup(async read => {
      await start(read);
      await audio(player => eventually(() => player('!audio.paused && audio.currentTime > 0.1'), 'First paragraph is silent'));
      await click(read, '#next');
      await status(read, 'loading');
      await audio(player => eventually(() => player('audio.paused'), 'The previous paragraph is still playing'));
      unblock();
      await status(read, 'playing');
      assert.equal(await read("document.querySelector('#snippet').innerText"), paragraphs[0]);
      await audio(player => eventually(() => player('!audio.paused && audio.currentTime > 0'), 'Second paragraph is silent'));
    });
  } finally { unblock(); }
});

test('Alt-click on the continuation of a list item starts at that part of the instruction', async t => {
  const tail = 'Then fold the paper.';
  const list = '<ol><li>Take a sheet.<ul><li>Mark the corners.</li></ul><span>' + tail + '</span></li></ol>';
  const {page, popup} = await openArticle(t, {body: prose + list});
  await popup(start);
  await page.getByText(tail, {exact: true}).click({modifiers: ['Alt']});
  await popup(async read => {
    await eventually(async () => await read("document.querySelector('#snippet').innerText") === tail,
      'Clicking the continuation jumped to the beginning of the list item');
  });
});

test('an old article click cannot end the selected passage now being read in that tab', async t => {
  const {page, popup, audio} = await openArticle(t);
  await popup(start);
  await page.getByText(paragraphs[0], {exact: true}).evaluate(node => {
    const range = document.createRange();
    range.selectNodeContents(node);
    getSelection().removeAllRanges();
    getSelection().addRange(range);
  });
  await popup(async read => {
    await click(read, '#read-selection');
    await eventually(async () => await read("document.querySelector('#snippet').innerText") === paragraphs[0],
      'The selected passage did not replace the article');
    await status(read, 'playing');
  });
  const id = await audio(player => player('audioPlayId'));
  await page.getByText(paragraphs[2], {exact: true}).click({modifiers: ['Alt']});
  await popup(async read => {
    assert.equal(await read('document.body.dataset.status'), 'playing');
    assert.equal(await read("document.querySelector('#snippet').innerText"), paragraphs[0]);
    assert.equal(await audio(player => player('audioPlayId')), id);
  });
});

// Count audio playback events to distinguish segments actually started from speculative HTTP prefetches.
async function readToEnd(read, api) {
  await read(`window.audibleFragments = new Set();
    if (!window.playbackObserver) {
      window.playbackObserver = message => {
        if (message.type === 'player-playing') window.audibleFragments.add(message.playId);
      };
      chrome.runtime.onMessage.addListener(window.playbackObserver);
    }`);
  const previous = api.reads.length;
  await click(read, '#play');
  await eventually(() => api.reads.length > previous, 'The reader did not request a new reading');
  await eventually(() => read("['done', 'partial', 'error'].includes(document.body.dataset.status)"),
    'Reading did not reach a terminal state');
  assert.deepEqual(api.reads.at(-1).paragraphs, [heading, ...paragraphs]);
  return read(`({
    started: window.audibleFragments.size,
    snippet: document.querySelector('#snippet').innerText,
    error: document.querySelector('#error').hidden ? '' : document.querySelector('#error').innerText,
    status: document.body.dataset.status
  })`);
}

test('R01 • a complete reading plays the heading and every paragraph, then reports completion', async t => {
  const {api, popup} = await openArticle(t, {seconds: 0.25});
  await popup(async read => {
    const result = await readToEnd(read, api);
    assert.equal(result.started, 4);
    assert.equal(result.status, 'done');
    assert.match(result.snippet, /дочитано|чтение завершено|finished|complete|read to the end/i);
    assert.equal(result.error, '');
  });
});

for (const [id, story, failures] of [
  ['R02', 'one unavailable middle paragraph is reported after the other paragraphs finish', ['2']],
  ['R03', 'when all audio fails the reader explains the failure without claiming full completion', ['0', '1', '2', '3']],
]) {
  test(`${id} • ${story}`, async t => {
    const {api, popup} = await openArticle(t, {seconds: 0.25});
    for (const index of failures) api.failAudioIds.add(index);
    await popup(async read => {
      const result = await readToEnd(read, api);
      assert.equal(result.started, 4 - failures.length);
      assert.doesNotMatch(result.snippet, /^(?:дочитано до конца|read to the end|finished reading)(?:[.!]|$)/i,
        `After ${result.started}/4 fragments played the reader claimed full completion: ${JSON.stringify(result)}`);
      const feedback = [result.snippet, result.error].join(' ');
      assert.match(feedback, failures.length === 1 ? /skipped 1 of 4/i : /could not read the text aloud.*HTTP 503/i,
        'The listener needs visible feedback about missing audio');
      if (failures.length === 1) {
        assert.match(feedback, /\d|один|одна|одно|one/i, 'The partial reading should identify what was missed');
      }
    });
  });
}

test('R04 • after the speech service recovers, starting again plays all previously unavailable audio', async t => {
  const {api, popup} = await openArticle(t, {seconds: 0.25});
  for (const index of ['0', '1', '2', '3']) api.failAudioIds.add(index);
  await popup(async read => {
    assert.equal((await readToEnd(read, api)).started, 0);
    api.failAudioIds.clear();
    const retry = await readToEnd(read, api);
    assert.equal(retry.started, 4);
    assert.equal(retry.status, 'done');
    assert.equal(retry.error, '');
  });
});

for (const [id, format] of [['R05', 'paragraph'], ['R06', 'inline']]) {
  test(`${id} • a nested list with ${format} parent text reads every step once in document order`, async t => {
    const steps = ['Store the pears on a separate shelf.', 'Place heavy fruit on the bottom.',
      'Leave space above the fruit.', 'Write the date on each box.'];
    const parent = format === 'paragraph' ? `<p>${steps[0]}</p>` : steps[0];
    const list = `<ol><li>${parent}<ul><li>${steps[1]}</li><li>${steps[2]}</li></ul></li><li>${steps[3]}</li></ol>`;
    const {api, popup, page} = await openArticle(t, {body: prose + list});
    assert.ok(await page.getByText(steps[0], {exact: false}).first().isVisible());
    await popup(start);
    assert.equal(api.reads[0].paragraphs.join(' '), [heading, ...paragraphs, ...steps].join(' '));
  });
}

test('a parent list item can continue after its nested steps', async t => {
  const steps = ['Pick a small basket.', 'Wrap the first pear.', 'Place it inside.', 'Then close the basket.'];
  const list = `<ol><li>${steps[0]}<ul><li>${steps[1]}</li><li>${steps[2]}</li></ul>${steps[3]}</li></ol>`;
  const {api, popup} = await openArticle(t, {body: prose + list});
  await popup(start);
  assert.deepEqual(api.reads[0].paragraphs, [heading, ...paragraphs, ...steps]);
});

for (const [id, location] of [['R07', 'same'], ['R08', 'another']]) {
  test(`${id} • follow a story into ${location === 'same' ? 'the same' : 'another'} tab and explicitly switch the reading`, async t => {
    const newTitle = 'The harbour';
    const link = `<a href="/articles/next" ${location === 'another' ? 'target="_blank"' : ''}>Next article</a>`;
    const {api, context, page, popup} = await openArticle(t, {body: prose + link});
    await articleURL(context, 'next', newTitle);
    await popup(start);
    const next = location === 'another' ? context.waitForEvent('page') : Promise.resolve(page);
    await page.getByRole('link', {name: 'Next article'}).click();
    const destination = await next;
    await destination.waitForURL('**/articles/next');
    await destination.bringToFront();
    await popup(async read => {
      await status(read, 'playing');
      assert.equal(await read("document.querySelector('#title').innerText"), heading);
      assert.equal(api.reads.length, 1, 'Following a link must not silently replace ongoing audio');
      assert.ok(await read("document.querySelector('#here').getBoundingClientRect().height > 0"),
        'The listener must be able to switch to the newly opened article');
      await click(read, '#here');
      await eventually(() => read(`document.querySelector('#title').innerText === '${newTitle}' &&
        document.body.dataset.status === 'playing'`), 'The new article did not start');
      assert.equal(api.reads.at(-1).paragraphs[0], newTitle);
    });
  });
}

test('R09 • closing the source tab stops its audio and frees the reader for a new article', async t => {
  const {api, context, page, popup, audio} = await openArticle(t);
  await popup(start);
  const replacement = await context.newPage();
  await replacement.goto(await articleURL(context, 'replacement', 'After the storm'));
  await page.close();
  await replacement.bringToFront();
  await popup(async read => {
    await status(read, 'idle');
    await audio(player => eventually(() => player('audio.paused'), 'Audio from the closed tab is still playing'));
    await start(read);
    assert.equal(api.reads.at(-1).paragraphs[0], 'After the storm');
  });
});

for (const [id, changeVoice] of [['R10', false], ['R11', true]]) {
  const story = changeVoice ? 'change the active voice on pause and resume the current paragraph'
    : 'pause, close the popup, reopen it and resume the current paragraph';
  test(`${id} • ${story}`, async t => {
    const {api, popup, audio} = await openArticle(t);
    // A distinct duration and URL identify audio generated for the newly selected voice.
    // Replaying the cached original after saving a new preference must not pass this case.
    const newDuration = 45;
    if (changeVoice) {
      const newAudio = sampleWav(newDuration);
      api.handleRequest = ({url, body, response, json}) => {
        if (url.pathname === '/prefetch' && body.voices?.en === 'en_1') {
          api.reads.push(body);
          json(200, {ids: body.paragraphs.map((_, i) => 'new-voice-' + i), langs: body.paragraphs.map(() => 'en')});
          return true;
        }
        if (url.pathname.startsWith('/audio/new-voice-')) {
          response.writeHead(200, {'Content-Type': 'audio/wav'});
          response.end(newAudio);
          return true;
        }
        return false;
      };
    }
    let offset;
    await popup(async read => {
      await start(read);
      await audio(player => eventually(() => player('audio.currentTime > 0.65 && !audio.paused'), 'No active audio'));
      await click(read, '#play');
      await status(read, 'paused');
      offset = await audio(player => player('audio.currentTime'));
      if (changeVoice) {
        await click(read, '#open-settings');
        await eventually(() => read("!!document.querySelector('#voice-en option[value=en_1]')"), 'Voice list unavailable');
        await read(`const select = document.querySelector('#voice-en');
          select.value = 'en_1'; select.dispatchEvent(new Event('change', {bubbles:true}));`);
        await eventually(() => api.reads.at(-1).voices?.en === 'en_1', 'New voice was not queued');
        await click(read, '#back-to-reader');
      }
    });
    await popup(async read => {
      await status(read, 'paused');
      assert.ok(await audio(player => player('audio.paused')), 'Audio must stay quiet until Resume');
      await click(read, '#play');
      await status(read, 'playing');
      await audio(async player => {
        if (changeVoice) assert.equal(await player('audio.duration'), newDuration, 'Resume played audio from the old voice');
        const position = await player('audio.currentTime');
        assert.ok(position + 0.15 >= offset, `Resume lost the listening position: ${offset} to ${position}`);
        await eventually(() => player(`!audio.paused && audio.currentTime > ${position}`), 'Audio did not advance after Resume');
      });
      assert.equal(api.reads.length, changeVoice ? 2 : 1);
    });
  });
}

test('R12 • Next and Previous move the highlight and the panel together and stop at the first paragraph', async t => {
  const {page, popup, api} = await openArticle(t);
  await popup(async read => {
    await start(read);
    assert.ok(await read("document.querySelector('#prev').disabled"));
    await click(read, '#next');
    await eventually(() => read(`document.querySelector('#snippet').innerText === '${paragraphs[0]}'`),
      'Next did not show the first body paragraph');
    await eventually(async () => await page.locator('.voiceon-current').textContent() === paragraphs[0],
      'The highlight did not follow Next');
    await click(read, '#prev');
    await eventually(() => read("document.querySelector('#prev').disabled"), 'Previous was not disabled at the start');
    await eventually(async () => await page.locator('.voiceon-current').textContent() === heading,
      'The highlight did not follow Previous');
    assert.equal(api.reads.length, 1);
  });
});

test('R13 • trying Read selection with no selection explains the action and preserves the current audio', async t => {
  const {popup, api, audio} = await openArticle(t);
  await popup(async read => {
    await start(read);
    const before = await audio(player => player('audioPlayId'));
    await click(read, '#read-selection');
    await eventually(() => read("!document.querySelector('#error').hidden && !!document.querySelector('#error').innerText"),
      'Missing selection was not explained');
    await status(read, 'playing');
    assert.ok(await audio(player => player(`audioPlayId === ${JSON.stringify(before)} && !audio.paused`)));
    assert.equal(api.reads.length, 1);
  });
});

test('R14 • Alt-click an article paragraph and continue there when the toolbar is reopened', async t => {
  const {page, popup} = await openArticle(t);
  await popup(start);
  await page.getByText(paragraphs[2], {exact: true}).click({modifiers: ['Alt']});
  await popup(async read => {
    await status(read, 'playing');
    await eventually(() => read(`document.querySelector('#snippet').innerText === '${paragraphs[2]}'`),
      'Alt-click did not move the reading to the chosen paragraph');
    assert.ok(await read("document.querySelector('#next').disabled"), 'Next must stop at the last paragraph');
    assert.equal(await page.locator('.voiceon-current').textContent(), paragraphs[2]);
  });
});

test('R15 • selecting one sentence during an article replaces the reading with only that selection', async t => {
  const {page, api, popup} = await openArticle(t);
  await popup(start);
  await page.getByText(paragraphs[1], {exact: true}).evaluate(node => {
    const range = document.createRange();
    range.selectNodeContents(node);
    getSelection().removeAllRanges();
    getSelection().addRange(range);
  });
  await popup(async read => {
    await click(read, '#read-selection');
    await eventually(() => api.reads.length === 2, 'Selection did not replace the reading');
    await eventually(() => read(`document.querySelector('#snippet').innerText === '${paragraphs[1]}' &&
      document.body.dataset.status === 'playing'`), 'Selected text did not start playing');
    assert.deepEqual(api.reads[1].paragraphs, [paragraphs[1]]);
    assert.ok(await read("document.querySelector('#next').disabled"));
    assert.equal(await page.locator('.voiceon-current').count(), 0, 'Highlight from the old reading is still visible');
  });
});

test('R16 • a tutorial reads inline code as part of the sentence and skips standalone code blocks', async t => {
  const mixed = 'The status command shows whether the lighthouse is running.';
  const code = '<p>The <code>status</code> command shows whether the lighthouse is running.</p>' +
    '<pre><code>echo demonstration</code></pre><p><code>example_command --demo</code></p>';
  const {api, popup} = await openArticle(t, {body: prose + code});
  await popup(start);
  assert.deepEqual(api.reads[0].paragraphs, [heading, ...paragraphs, mixed]);
});

const setRange = (read, id, value) => read(`(() => {
  const range = document.getElementById(${JSON.stringify(id)});
  range.value = ${JSON.stringify(String(value))};
  range.dispatchEvent(new Event('input', {bubbles: true}));
})()`);

test('R17 • setting reading volume to zero stays silent across Next until the listener raises it', async t => {
  const {popup, audio, api} = await openArticle(t);
  await popup(async read => {
    await start(read);
    await setRange(read, 'volume', 0);
    await audio(player => eventually(() => player('audio.volume === 0 && !audio.paused'), 'The current paragraph did not mute'));
    await click(read, '#next');
    await eventually(() => read(`document.querySelector('#snippet').innerText === '${paragraphs[0]}' &&
      document.body.dataset.status === 'playing'`), 'The next paragraph did not start');
    assert.ok(await audio(player => player('audio.volume === 0 && !audio.paused')), 'The next paragraph started unmuted');
    await setRange(read, 'volume', 0.35);
    await audio(player => eventually(() => player('Math.abs(audio.volume - 0.35) < 0.001'),
      'The volume slider did not restore the chosen level'));
    assert.equal(api.reads.length, 1);
  });
});

test('R18 • change reading speed while paused, then resume the same audio at the requested speed', async t => {
  const {popup, audio, api} = await openArticle(t);
  await popup(async read => {
    await start(read);
    await click(read, '#play');
    await status(read, 'paused');
    const before = await audio(player => player('audioPlayId'));
    await setRange(read, 'rate', 1.5);
    await audio(player => eventually(() => player('audio.paused && audio.playbackRate === 1.5'),
      'Changing speed must take effect without starting the audio'));
    await click(read, '#play');
    await status(read, 'playing');
    assert.ok(await audio(player => player(`!audio.paused && audio.playbackRate === 1.5 &&
      audioPlayId === ${JSON.stringify(before)}`)), 'Changing speed lost the current playing paragraph');
    assert.equal(api.reads.length, 1);
  });
});

test('R19 • opening and closing an unrelated tab leaves the active article playing', async t => {
  const {page, popup, audio, api, context} = await openArticle(t);
  await popup(start);
  const before = await audio(player => player('audioPlayId'));
  const other = await context.newPage();
  await other.goto(await articleURL(context, 'other', 'A different article'));
  await other.close();
  await page.bringToFront();
  await popup(async read => {
    await status(read, 'playing');
    assert.equal(await read("document.querySelector('#title').innerText"), heading);
    assert.ok(await audio(player => player(`!audio.paused && audioPlayId === ${JSON.stringify(before)}`)));
    assert.equal(api.reads.length, 1);
  });
});

test('R20 • jumping to a section in the same article keeps the current reading and listening position', async t => {
  const {page, popup, audio, api} = await openArticle(t, {
    body: prose + '<a href="#appendix">Jump to appendix</a><h2 id="appendix">Appendix</h2>',
  });
  await popup(start);
  const before = await audio(player => player('audioPlayId'));
  await page.getByRole('link', {name: 'Jump to appendix'}).click();
  await page.waitForURL('**/articles/first#appendix');
  await popup(async read => {
    await status(read, 'playing');
    assert.ok(await read("document.querySelector('#here').hidden"), 'An anchor jump was treated as a new article');
    assert.ok(await audio(player => player(`!audio.paused && audioPlayId === ${JSON.stringify(before)}`)));
    assert.equal(api.reads.length, 1);
  });
});
