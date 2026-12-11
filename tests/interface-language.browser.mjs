import assert from 'node:assert/strict';
import test from 'node:test';
import { readFile } from 'node:fs/promises';
import {launchVoiceOn, openPlayerMenu} from './ui-browser.mjs';

test('a fresh profile starts in English and remembers an explicit Russian interface across surfaces', async t => {
  const {popup, context} = await launchVoiceOn(t, { locale: 'ru-RU' });
  const page = await popup();
  assert.equal(await page.evaluate(() => navigator.language), 'ru-RU');
  assert.equal(await page.locator('html').getAttribute('lang'), 'en');
  await page.getByRole('button', {name:'Read page', exact:true}).waitFor();
  const video = await openPlayerMenu(context);
  await video.getByRole('switch', {name:'Voice-over', exact:true}).waitFor();
  await page.getByRole('link', {name:'Settings', exact:true}).click();
  const speech = page.locator('#reading-language');
  await speech.selectOption('en');
  await page.getByRole('combobox', {name:'Interface language'}).selectOption('ru');
  await page.getByRole('heading', {name:'Настройки'}).waitFor();
  assert.equal(await speech.inputValue(), 'en');
  await video.getByRole('switch', {name:'Озвучка', exact:true}).waitFor();
  const reopened = await popup();
  await reopened.getByRole('link', {name:'Настройки', exact:true}).click();
  await reopened.getByRole('combobox', {name:'Язык интерфейса'}).selectOption('en');
  await page.getByRole('heading', {name:'Settings'}).waitFor();
  await video.getByRole('switch', {name:'Voice-over', exact:true}).waitFor();
  assert.equal(await speech.inputValue(), 'en');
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
  await panel.getByRole('menuitemradio', {name:'Chinese'}).click();
  const page = await videoSettings();
  await page.locator('#tr-kind').selectOption('openai');
  await page.locator('#tr-url').fill('https://example.invalid/v1');
  await page.locator('#tr-model').fill('draft-model');
  await page.locator('#tr-key').fill('unsaved-test-key');
  await page.locator('#ui-language').selectOption('ru');
  await page.getByRole('button', {name:'Сохранить настройки перевода'}).waitFor();
  assert.match(await page.locator('#tr-hint').innerText(), /Субтитры будут отправлены на https:\/\/example.invalid/);
  assert.equal(await page.locator('#tr-key').inputValue(), 'unsaved-test-key');
  assert.equal(await page.locator('#tr-model').inputValue(), 'draft-model');
  await panel.getByRole('dialog').getByRole('button', {name: 'Перевод на Китайский', exact:true}).waitFor();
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
