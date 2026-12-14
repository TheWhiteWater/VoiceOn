const el = id => document.getElementById(id);
const messages = {
  permission: 'Your account has not granted direct model access.',
  model: 'Reload this page and choose an available model.',
  identity: 'Could not verify the account. Sign in again with the original account.',
  network: 'Could not reach OpenAI. Check your connection.',
  limit: 'Request limit reached. Check ChatGPT usage before retrying.',
  signin: 'Sign in again to continue.',
  expired: 'Sign-in expired. Try again.',
  installation: 'Open VoiceOn from the unpacked extension directory on this computer.',
  incomplete: 'ChatGPT returned an incomplete translation.',
  length: 'The full transcript or translation exceeds the model limit.',
  interrupted: 'The connection ended before the translation was complete.',
  filtered: 'ChatGPT stopped the response due to a content filter.',
  unavailable: 'The service is temporarily unavailable. Try again later.',
  rate: 'Too many requests. Try again later.',
  stream_error: 'ChatGPT returned a stream error.',
  failed: 'ChatGPT could not complete the request.',
  empty: 'ChatGPT returned no translation.',
  revocation: 'Disconnected locally. Check your connected apps in ChatGPT to revoke access.',
  service: 'Request failed. Check the VoiceOn server and try again.'
};
async function call(action, extra = {}) {
  const r = await fetch('http://127.0.0.1:3610/chatgpt', {
    method: 'POST', headers: {'Content-Type':'application/json'}, redirect:'error',
    body: JSON.stringify({action, ...extra}), signal: AbortSignal.timeout(action === 'test' ? 180000 : 55000)
  });
  const data = await r.json();
  if (!r.ok) throw new Error(data.detail);
  return data;
}
let timer, busy = false;
function controls() {
  for (const node of document.querySelectorAll('button, select, input')) node.disabled = busy;
  el('activate').disabled = busy || !el('consent').checked || !el('model').value;
}
async function run(fn) {
  if (busy) return;
  clearTimeout(timer);
  busy = true;
  controls();
  el('error').textContent = '';
  try { await fn(); }
  catch (e) { el('error').textContent = messages[e.message] || messages.service; }
  finally { busy = false; controls(); }
}
async function show(state) {
  const {connected, waiting, notice, model} = state;
  el('status').textContent = waiting ? 'Finish signing in with OpenAI…' :
    connected ? model ? 'Using ChatGPT plan · ' + model : 'Connected. Your current translator is unchanged.' :
    'Disconnected';
  el('error').textContent = notice ? messages[notice] || messages.service : '';
  el('login').hidden = waiting || (connected && notice !== 'signin');
  el('logout').hidden = !connected && !waiting;
  el('options').hidden = true;
  el('consent').checked = false;
  if (waiting) {
    timer = setTimeout(() => run(refresh), 1500);
  } else if (connected) {
    try {
      const {models} = await call('models');
      el('model').replaceChildren(...models.map(m => new Option(m.name, m.id)));
      if (models.some(m => m.id === model)) el('model').value = model;
      el('options').hidden = false;
    } catch (err) { el('login').hidden = false; throw err; }
  }
}
async function refresh() { await show(await call('status')); }
el('login').onclick = () => run(async () => {
  const url = new URL((await call('login')).url);
  if (url.origin !== 'https://auth.openai.com' || url.pathname !== '/api/accounts/authorize') throw new Error();
  await chrome.tabs.create({url:url.href});
  await refresh();
});
el('logout').onclick = () => run(async () => {
  el('result').textContent = '';
  await show(await call('disconnect'));
});
el('model').onchange = () => {
  el('result').textContent = '';
  el('consent').checked = false;
  controls();
};
el('consent').onchange = controls;
el('test').onclick = () => run(async () => {
  el('result').textContent = 'Translating…';
  try {
    const {sample, ms} = await call('test', {model:el('model').value});
    el('result').textContent = sample + ' · ' + ms + ' ms';
  } catch (err) { el('result').textContent = ''; throw err; }
});
el('activate').onclick = () => run(async () => {
  const state = await call('activate', {model:el('model').value, consent:el('consent').checked});
  await show(state);
});
run(refresh);
