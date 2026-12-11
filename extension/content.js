// VoiceOn content script: finds the article with Readability, cuts it into paragraphs that map back to
// live elements, and highlights the one being read. Injected on demand by background.js.
(() => {
  // Already here in this version: nothing to do. A copy from another version (the extension was updated with
  // the tab open) is taken down first, so its listener does not answer with old code.
  const VERSION = chrome.runtime.getManifest().version;
  const prev = window.__voiceOn;
  if (prev?.alive() && prev.version === VERSION) return;
  try { prev?.dispose?.(); } catch {}
  const BLOCKS = 'p, h1, h2, h3, h4, h5, h6, li, blockquote, figcaption, dt, dd, td, th';
  // Code is not read aloud: a terminal dump of a few thousand characters is minutes of noise and a busy CPU.
  const CODE_BLOCK = 'pre, textarea, .highlight, .codehilite, .code-block, .hljs, [data-language]';
  const INLINE_CODE = 'code, kbd, samp';
  const norm = (s) => s.replace(/\s+/g, ' ').trim();
  const words = (s) => /[\p{L}\p{N}]/u.test(s);
  const key = (s) => norm(s).toLowerCase();
  let pageBlocks = [];   // live block and its text nodes for each spoken paragraph
  let current = -1;

  // Give each block its own text, flushing before nested blocks to preserve document order.
  function blocks(root) {
    const result = [];
    function flush(block) {
      const text = norm(block.text);
      if (text && norm(block.code).length / text.length < 0.9) result.push({ el: block.el, text, nodes: block.nodes });
      block.text = block.code = '';
      block.nodes = [];
    }
    function walk(node, block, inCode = false) {
      if (node.nodeType === Node.TEXT_NODE && block) {
        block.text += node.data;
        block.nodes.push(node);
        if (inCode) block.code += node.data;
      }
      if (node.nodeType !== Node.ELEMENT_NODE || node.matches(CODE_BLOCK + ', script, style')) return;
      const own = node.matches(BLOCKS);
      if (own) {
        if (block) flush(block);
        block = { el: node, text: '', code: '', nodes: [] };
      }
      if (block && node.matches('br')) block.text += ' ';
      for (const child of node.childNodes) walk(child, block, inCode || node.matches(INLINE_CODE));
      if (own) flush(block);
    }
    walk(root, null);
    return result;
  }

  function extract() {
    let article = null;
    try { article = new Readability(document.cloneNode(true), { keepClasses: true }).parse(); } catch {}   // classes mark code blocks
    let title = norm(article?.title || document.title || '');
    let texts;
    if (article?.content) {
      const doc = new DOMParser().parseFromString(article.content, 'text/html');
      texts = blocks(doc.body).map(({ text }) => text);
    } else {
      texts = blocks(document.body).filter(({ el, text }) => text.length >= 40 || el.closest('li')).map(({ text }) => text);
    }
    texts = texts.filter((t, i, a) => t.length >= 2 && words(t) && t !== a[i - 1]);
    if (title && key(texts[0] || '') !== key(title)) texts.unshift(title);

    // map each paragraph back to the page: exact text first, then the first 80 characters
    const live = blocks(document.body).filter(({ el }) => el.offsetParent !== null || el.getClientRects().length);
    const byText = new Map(), byHead = new Map();
    for (const block of live) {
      const { text } = block;
      const k = key(text);
      if (!k) continue;
      (byText.get(k) || byText.set(k, []).get(k)).push(block);
      const h = k.slice(0, 80);
      (byHead.get(h) || byHead.set(h, []).get(h)).push(block);
    }
    const take = (m, k) => { const a = m.get(k); return a && a.length ? a.shift() : null; };
    const found = texts.map((t) => take(byText, key(t)) || take(byHead, key(t).slice(0, 80)));

    // one entry per page block; background.js splits mixed-language blocks (lang.js) and highlights by block
    // index, so this script depends on nothing else being injected next to it
    pageBlocks = found;
    return { title, paragraphs: texts, lang: document.documentElement.lang || article?.lang || '', url: location.href.split('#')[0] };
  }

  function highlight(i) {
    clear();
    current = i;
    const el = pageBlocks[i]?.el;
    if (!el) return;
    el.classList.add('voiceon-current');
    const r = el.getBoundingClientRect();
    if (r.top < 0 || r.bottom > window.innerHeight) el.scrollIntoView({ block: 'center', behavior: 'smooth' });
  }

  function clear() {
    pageBlocks[current]?.el.classList.remove('voiceon-current');
    current = -1;
  }

  // alt+click on a paragraph: read from there
  const onClick = (e) => {
    if (!e.altKey || current < 0) return;
    const node = document.caretPositionFromPoint?.(e.clientX, e.clientY)?.offsetNode
      || document.caretRangeFromPoint?.(e.clientX, e.clientY)?.startContainer;
    let i = -1;
    for (const [index, block] of pageBlocks.entries()) {
      if (!block?.el.contains(e.target)) continue;
      if (block.nodes.includes(node)) { i = index; break; }
      const previous = pageBlocks[i]?.el;
      if (!previous || (previous !== block.el && previous.contains(block.el))) i = index;
    }
    if (i < 0) return;
    e.preventDefault();
    chrome.runtime.sendMessage({ to: 'bg', type: 'seek', index: i }).catch(() => {});
  };
  document.addEventListener('click', onClick, true);

  // background.js calls extract/highlight/clear directly through window.__voiceOn (executeScript), so there
  // is no message listener here for an outdated copy to keep answering with

  function dispose() {
    clear();
    document.removeEventListener('click', onClick, true);
  }

  window.__voiceOn = { version: VERSION, alive: () => { try { return !!chrome.runtime?.id; } catch { return false; } },
    extract, highlight, clear, dispose };
})();
