const tell = (msg) => chrome.runtime.sendMessage({ to: 'bg', ...msg }).catch(() => {});
// errors of the player go to the error log (area player)
addEventListener('error', (e) => tell({ type: 'log', area: 'player', message: e.error?.stack || e.message }));
addEventListener('unhandledrejection', (e) => tell({ type: 'log', area: 'player', message: e.reason?.stack || String(e.reason) }));
