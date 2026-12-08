// This page carries only a signed job URL, never profile values.
(async () => {
  const match = location.pathname.match(/^\/autocareer-launch\/([a-f0-9]{48})$/);
  if (!match || window.top !== window) return;
  try {
    const ticket = JSON.parse(document.querySelector('pre').textContent);
    if (ticket.token !== match[1]) return;
    const result = await chrome.runtime.sendMessage({ type: 'autocareer:launch', ticket });
    if (!result?.ok) document.querySelector('p').textContent = 'Pair AutoCareer AI with Chrome first, then try Open & Fill again.';
  } catch (_) {
    // Other loopback pages are outside the workflow.
  }
})();
