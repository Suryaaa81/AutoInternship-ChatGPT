/* Keyboard shortcut, first-run setup, and fills started from the Fill button on the page (bridge.js). */
importScripts('runner.js');

chrome.runtime.onInstalled.addListener(({ reason }) => {
  if (reason === 'install') chrome.runtime.openOptionsPage();
});

chrome.commands.onCommand.addListener(async (command, tab) => {
  if (command !== 'fill-page' || !tab || tab.id == null) return;
  try {
    const r = await runFill(tab.id);
    badge(tab.id, String(r.filled), '#1E7B4E');
  } catch (_) {
    badge(tab.id, '!', '#A8650A');
  }
});

// The Fill button (bridge.js) can't inject autofill.js itself, so it asks here after a real click.
// Only AutoInternship's own scripts can send this message; web pages can't. It fills only the frame
// that asked, and never attaches the stored resume, because Claude attaches one tailored to each job.
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (!msg || msg.type !== 'autointernship:fill' || !sender.tab) return false;
  (async () => {
    const { settings } = await chrome.storage.local.get('settings');
    if (settings && settings.fillButton === false) return reply({ ok: false, error: 'The Fill button is turned off on the AutoCareer AI profile page.' });
    const r = await runFill(sender.tab.id, { frameId: sender.frameId, skipResume: true });
    badge(sender.tab.id, String(r.filled), '#1E7B4E');
    reply({ ok: true, ...r });
  })().catch((err) => reply({ ok: false, error: String((err && err.message) || err) }));
  return true; // the reply comes later
});

// An iCIMS form shown in a frame (bridge.js, "Open this form on its own page") asks for a link to it on the
// page at the top of the tab. The address is the one Chrome reports for that frame, never one the page
// supplies, and only an iCIMS form page's. The reply says whether the page at the top showed the link.
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (!msg || msg.type !== 'autointernship:framed-form' || !sender.tab || !sender.frameId) return false;
  let url;
  try { url = new URL(sender.url); } catch (_) { return false; }
  if (url.protocol !== 'https:' || !/\.icims\.com$/.test(url.hostname) || !url.pathname.startsWith('/forms')) return false;
  chrome.tabs.sendMessage(sender.tab.id, { type: 'autointernship:open-frame', url: url.href }, { frameId: 0 })
    .then((r) => reply({ ok: !!(r && r.ok) }), () => reply({ ok: false }));
  return true; // the reply comes later
});

function badge(tabId, text, color) {
  chrome.action.setBadgeBackgroundColor({ tabId, color });
  chrome.action.setBadgeText({ tabId, text });
  setTimeout(() => chrome.action.setBadgeText({ tabId, text: '' }), 6000);
}

const automationHosts = new Set(['job-boards.greenhouse.io', 'boards.greenhouse.io', 'jobs.lever.co',
                                 'jobs.eu.lever.co', 'jobs.ashbyhq.com']);
const armedTabs = new Map();
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (msg?.type !== 'autocareer:launch' || sender.frameId !== 0 || !sender.tab) return false;
  (async () => {
    const origin = new URL(sender.url);
    const ticket = msg.ticket;
    const target = new URL(ticket.url);
    if (origin.protocol !== 'http:' || origin.hostname !== '127.0.0.1' ||
        origin.pathname !== '/autocareer-launch/' + ticket.token || !/^[a-f0-9]{48}$/.test(ticket.token) ||
        target.protocol !== 'https:' || !automationHosts.has(target.host) ||
        !/^[a-f0-9]{64}$/.test(ticket.signature)) return reply({ok:false});
    const { automationKey } = await chrome.storage.local.get('automationKey');
    if (!automationKey) return reply({ok:false});
    const encoder = new TextEncoder();
    const key = await crypto.subtle.importKey('raw', encoder.encode(automationKey),
                                            {name:'HMAC', hash:'SHA-256'}, false, ['verify']);
    const signature = Uint8Array.from(ticket.signature.match(/../g), hex => parseInt(hex, 16));
    const valid = await crypto.subtle.verify('HMAC', key, signature, encoder.encode(ticket.token + '\n' + ticket.url));
    if (!valid) return reply({ok:false});
    armedTabs.set(sender.tab.id, {host: target.host, path: target.pathname, expires: Date.now() + 20000});
    await chrome.tabs.update(sender.tab.id, {url: target.href});
    reply({ok:true});
  })().catch(() => reply({ok:false}));
  return true;
});

chrome.tabs.onUpdated.addListener(async (tabId, changes, tab) => {
  const armed = armedTabs.get(tabId);
  if (!armed || changes.status !== 'complete' || !tab.url) return;
  const target = new URL(tab.url);
  if (target.hostname === '127.0.0.1') return;
  armedTabs.delete(tabId);
  if (Date.now() > armed.expires || !automationHosts.has(target.host) ||
      target.protocol !== 'https:' || armed.host !== target.host || armed.path !== target.pathname) return;
  try {
    // Fill only the top-frame application, with no automatic resume upload.
    const r = await runFill(tabId, {frameId: 0, skipResume: true});
    badge(tabId, String(r.filled), '#1E7B4E');
  } catch (_) {
    badge(tabId, '!', '#A8650A');
  }
});
chrome.tabs.onRemoved.addListener(tabId => armedTabs.delete(tabId));
