document.querySelector('form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const input = document.querySelector('#key');
  const key = input.value.trim();
  const state = document.querySelector('#state');
  if (!/^[a-f0-9]{64}$/.test(key)) {
    state.textContent = 'Paste the complete key from the dashboard.';
    return;
  }
  await chrome.storage.local.set({ automationKey: key });
  input.value = '';
  state.textContent = 'Pairing saved. You can close this tab.';
});
