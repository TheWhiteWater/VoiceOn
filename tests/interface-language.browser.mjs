import assert from 'node:assert/strict';
import test from 'node:test';
import { readFile } from 'node:fs/promises';
import {launchVoiceOn, openPlayerMenu} from './ui-browser.mjs';

test('both products start in English in a Russian browser and remember independent language choices', async t => {
  const {popup, context, workers} = await launchVoiceOn(t, {locale: 'ru-RU', product: 'both'});
  const reader = await popup('page-reader'), video = await popup('voiceon');
  const player = await openPlayerMenu(context);
  assert.notEqual(workers['page-reader'].url(), workers.voiceon.url());
  assert.equal(await reader.evaluate(() => navigator.language), 'ru-RU');
  await reader.getByRole('button', {name:'Read page', exact:true}).waitFor();
  await video.getByRole('heading', {name:'YouTube voice-over'}).waitFor();
  await reader.locator('#open-settings').click();
  await reader.locator('#reading-language').selectOption('en');
  await reader.locator('#ui-language').selectOption('ru');
  await reader.getByRole('heading', {name:'Настройки'}).waitFor();
  await player.getByRole('switch', {name:'Voice-over', exact:true}).waitFor();
  assert.equal(await video.locator('html').getAttribute('lang'), 'en');
  const reopened = await popup('page-reader');
  await reopened.getByRole('link', {name:'Настройки', exact:true}).click();
  await reopened.locator('#reading-language').waitFor();
  assert.equal(await reopened.locator('#reading-language').inputValue(), 'en');
  await video.locator('#open-settings').click();
  await video.locator('#ui-language').selectOption('ru');
  await player.getByRole('switch', {name:'Озвучка', exact:true}).waitFor();
  await reopened.locator('#ui-language').selectOption('en');
  await reader.getByRole('heading', {name:'Settings'}).waitFor();
  assert.equal(await video.locator('html').getAttribute('lang'), 'ru');
});

test('first-run setup and language choice are available while the companion is offline', async t => {
  const {popup, api} = await launchVoiceOn(t);
  api.online = false;
  const page = await popup();
  await page.getByRole('button', {name:'Start server', exact:true}).waitFor();
  await page.getByRole('link', {name:'Settings', exact:true}).click();
  await page.getByRole('combobox', {name:'Interface language'}).selectOption('ru');
  await page.getByRole('button', {name:'Запустить сервер', exact:true}).waitFor();
  assert.equal(await page.locator('html').getAttribute('lang'), 'ru');
});


test('changing the menu language preserves an unsaved translator and the chosen voice-over language', async t => {
  const {context, videoSettings, api} = await launchVoiceOn(t);
  const panel = await openPlayerMenu(context);
  await panel.getByRole('button', {name: /Translate to/}).click();
  await panel.getByRole('menuitemradio', {name:'Ukrainian'}).click();
  const page = await videoSettings();
  await page.locator('#tr-url').fill('https://example.invalid/v1');
  await page.locator('#tr-model').fill('draft-model');
  await page.locator('#tr-key').fill('unsaved-test-key');
  await page.locator('#ui-language').selectOption('ru');
  await page.getByRole('button', {name:'Сохранить настройки перевода'}).waitFor();
  assert.match(await page.locator('#tr-hint').innerText(), /Субтитры будут отправлены на https:\/\/example.invalid/);
  assert.equal(await page.locator('#tr-key').inputValue(), 'unsaved-test-key');
  assert.equal(await page.locator('#tr-model').inputValue(), 'draft-model');
  await panel.getByRole('dialog').getByRole('button', {name: 'Перевод на Украинский', exact:true}).waitFor();
  await page.locator('#tr-url').fill('unfinished');
  await page.getByRole('button', {name:'Сохранить настройки перевода'}).click();
  await page.getByText('Проверьте адрес API.', {exact:true}).waitFor();
  await page.locator('#ui-language').selectOption('en');
  await page.getByText('Check the API URL.', {exact:true}).waitFor();
  assert.equal(await page.locator('#tr-url').inputValue(), 'unfinished');
  assert.deepEqual(api.writes, []);
});

test('the local server page starts in English and keeps custom text and errors across language changes', async t => {
  const {context} = await launchVoiceOn(t, {locale:'ru-RU'});
  const origin = 'http://127.0.0.1:3610';
  const asset = (path) => readFile(new URL(path, import.meta.url), 'utf8');
  await context.route(origin + '/', async r => r.fulfill({contentType:'text/html; charset=utf-8', body:await asset('../test.html')}));
  await context.route(origin + '/ui.js', async r => r.fulfill({contentType:'text/javascript', body:await asset('../extension/ui.js')}));
  await context.route(origin + '/prefetch', r => r.fulfill({status:503, json:{code:'missingEnglish', detail:'No English voice'}}));
  const page = await context.newPage();
  await page.goto(origin);
  await page.getByRole('heading', {name:'VoiceOn server check'}).waitFor();
  const field = page.getByRole('textbox');
  assert.match(await field.inputValue(), /lake/);
  await field.fill('My own words, мой текст.');
  await page.getByRole('button', {name:'Read aloud'}).click();
  await page.locator('#log').filter({hasText:'No English voice is installed'}).waitFor();
  await page.getByRole('combobox', {name:'Interface language'}).selectOption('ru');
  await page.getByRole('heading', {name:'VoiceOn: проверка сервера'}).waitFor();
  assert.equal(await field.inputValue(), 'My own words, мой текст.');
  assert.match(await page.locator('#log').innerText(), /Нет английского голоса/);
  assert.equal(await page.getByRole('button', {name:'Прочитать'}).isEnabled(), true);
  await page.reload();
  assert.equal(await page.locator('html').getAttribute('lang'), 'ru');
  assert.match(await field.inputValue(), /озера/);
});

for (const edition of [true,'preview']) test('public VoiceOn only offers English and Ukrainian, edition ' + edition, async t => {
  const {context, videoSettings, workers} = await launchVoiceOn(t, {locale:'ru-RU', isPublic:edition});
  const page = await videoSettings();
  assert.deepEqual(await page.locator('#ui-language option').evaluateAll(os => os.map(o => o.value)), ['en','uk']);
  const panel = await openPlayerMenu(context);
  await panel.getByRole('button', {name:'Translate to English', exact:true}).click();
  assert.deepEqual(await panel.getByRole('menuitemradio').allTextContents().then(a => a.map(x => x.trim())), ['English','Ukrainian']);
  await panel.getByRole('menuitemradio', {name:'Ukrainian'}).click();
  assert.deepEqual(await page.locator('#tr-kind option').evaluateAll(os => os.map(o => o.value)), ['local','claude','chatgpt']);
  await page.getByRole('heading', {name:'Налаштування'}).waitFor();
  await panel.getByRole('button', {name:'Мова перекладу Українська', exact:true}).waitFor();
  assert.equal(await workers.voiceon.evaluate(async () => (await chrome.storage.local.get('dubLang')).dubLang), 'uk');
});

test('Ukrainian defaults to Qwen and remembers an explicit OmniVoice choice', async t => {
  const {context, workers, api, videoSettings} = await launchVoiceOn(t, {isPublic:true});
  api.translator = {kind:'claude',model:'claude'};
  const omni = 'omnivoice:female, middle-aged';
  api.dubVoices = {uk:['qwen-uk:female, middle-aged', omni], en:[omni]};
  const settings = await videoSettings();
  await settings.locator('#tr-kind').waitFor();
  assert.equal(await settings.locator('#tr-kind').inputValue(), 'claude');
  assert.equal(await settings.locator('#tr-save').isDisabled(), false);
  await settings.locator('#tr-kind').selectOption('local');
  assert.equal(await settings.locator('#tr-save').isDisabled(), false);
  await settings.locator('#uk-engine').selectOption('omnivoice');
  await settings.locator('#uk-engine').selectOption('qwen-uk');
  assert.equal(api.writes.length, 0);
  const panel = await openPlayerMenu(context);
  await panel.getByRole('button', {name:/Translate to/}).click();
  await panel.getByRole('menuitemradio', {name:'Ukrainian'}).click();
  await panel.getByRole('button', {name:/Голос Qwen3 Ukrainian/}).click({timeout:5000});
  await panel.getByRole('menuitemradio', {name:/OmniVoice/}).click();
  await panel.getByRole('button', {name:/Голос OmniVoice/}).waitFor({timeout:5000});
  assert.equal(await workers.voiceon.evaluate(async () => (await chrome.storage.local.get('dubVoices')).dubVoices.uk), omni);
  await panel.getByRole('button', {name:/Голос OmniVoice/}).click();
  await panel.getByRole('menuitemradio', {name:/Qwen3 Ukrainian/}).click();
  await panel.getByRole('button', {name:/Голос Qwen3 Ukrainian/}).waitFor({timeout:5000});
  assert.equal(await workers.voiceon.evaluate(async () => (await chrome.storage.local.get('dubVoices')).dubVoices.uk), 'qwen-uk:female, middle-aged');
});

test('public settings manage optional downloads and preserve shared models', async t => {
  const {api, videoSettings} = await launchVoiceOn(t, {isPublic:true});
  const calls = [];
  const qwen = {id:'qwen',state:'available',size:2516100892};
  api.handleRequest = ({url,body,json}) => {
    if (url.pathname !== '/models') return false;
    if (body.action) {
      calls.push(body);
      Object.assign(qwen, body.action === 'remove' ? {state:'available',removable:false} :
        {state:'downloading',progress:42});
    }
    json(200,{models:[{id:'omni',state:'required',size:3300000000}, qwen,
      {id:'whisper',state:'installed',size:3091755614,shared:true}]});
    return true;
  };
  const page = await videoSettings();
  const row = page.locator('[data-model=qwen]');
  await row.getByRole('button',{name:'Download'}).click({timeout:5000});
  assert.equal(await row.locator('progress').getAttribute('value'), '42');
  assert.equal(await page.locator('[data-model=whisper] button, [data-model=omni] button').count(),0);
  Object.assign(qwen,{state:'installed',removable:true});
  page.once('dialog', dialog => dialog.accept());
  await row.getByRole('button',{name:'Remove'}).click({timeout:5000});
  await row.getByRole('button',{name:'Download'}).waitFor({timeout:5000});
  assert.deepEqual(calls,[{id:'qwen',action:'download'},{id:'qwen',action:'remove'}]);
  assert.equal(await page.locator('#managed').isChecked(),false);
  await page.locator('#managed').check();
  assert.equal(await page.locator('#tr-fields').isVisible(),false);
  await page.locator('#tr-save').click();
  await page.locator('#tr-status').filter({hasText:/saved/i}).waitFor({timeout:5000});
  assert.deepEqual(api.writes.at(-1).translator,{kind:'local',managed:true});
});
