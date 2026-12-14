import assert from 'node:assert/strict';
import test from 'node:test';
import {launchVoiceOn} from './ui-browser.mjs';

for (const edition of [false, true, 'preview']) test(({true:'public',false:'personal',preview:'preview'})[edition] + ' connection tests just a sample before explicit activation', async t => {
  const {api, base, videoSettings, context} = await launchVoiceOn(t, {isPublic:edition});
  const calls = [];
  let connected = true, model = '';
  api.handleRequest = ({url, body, json, request}) => {
    if (url.pathname !== '/chatgpt') return false;
    calls.push([request.headers.origin, body]);
    if (body.action === 'disconnect') { connected = false; model = ''; }
    if (body.action === 'activate') model = body.model;
    json(200, body.action === 'models' ? {models:[{id:'demo',name:'Example'}]} :
      body.action === 'test' ? {sample:'З сьомої платформи',ms:314} : {connected,model});
    return true;
  };
  const page = await videoSettings();
  await page.selectOption('#tr-kind','chatgpt',{timeout:5000});
  const opened = context.waitForEvent('page',{timeout:5000});
  await page.click('#chatgpt-open',{timeout:5000});
  const chat = await opened;
  await chat.click('#test',{timeout:5000});
  await chat.getByText(/314 ms/).waitFor({timeout:5000});
  assert.equal(model,'');
  assert.ok(await chat.isDisabled('#activate'));
  await chat.check('#consent');
  await chat.click('#activate');
  await chat.getByText(/Using ChatGPT plan/).waitFor({timeout:5000});
  assert.equal(model,'demo');
  assert.ok(calls.find(([,b]) => b.action === 'activate')[1].consent);
  await chat.click('#logout');
  await chat.locator('#login').waitFor({timeout:5000});
  assert.ok(calls.every(([origin]) => origin + '/' === base),JSON.stringify(calls));
});

test('saving YouTube options preserves the linked model', async t => {
  const {api, videoSettings} = await launchVoiceOn(t, {isPublic:true});
  api.translator = {kind:'chatgpt', model:'demo'};
  const page = await videoSettings();
  assert.equal(await page.inputValue('#tr-kind'), 'chatgpt');
  await page.uncheck('#yt-translate');
  await page.click('#tr-save');
  await page.locator('#tr-save:enabled').waitFor({timeout:5000});
  assert.equal(api.writes.length, 1);
  assert.equal(api.writes[0].youtube_translate, false);
  assert.equal('translator' in api.writes[0], false);
  assert.equal(await (await videoSettings()).inputValue('#tr-kind'), 'chatgpt');
});
