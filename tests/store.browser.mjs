import assert from 'node:assert/strict';
import test from 'node:test';
import { launchVoiceOn, openPlayerMenu } from './ui-browser.mjs';

test('store build uses page captions and registers the running extension ID', async t => {
  const {context, videoSettings, base} = await launchVoiceOn(t, {isPublic: 'store'});
  const page = await videoSettings();
  assert.equal(await page.locator('#yt-captions').isVisible(), false);
  assert.equal(await page.locator('#setup code').first().textContent(),
    'sh install.sh --product voiceon --extension-id ' + new URL(base).hostname);
  const tab = await openPlayerMenu(context);
  const panel = tab.getByRole('dialog');
  await panel.getByRole('button', {name:'Caption settings'}).click();
  await panel.locator('[data-page=source]').click();
  assert.equal(await panel.getByText('Recognize speech').count(), 0);
  assert.ok(await panel.getByRole('menuitemradio').count());
});
