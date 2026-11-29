'use strict';
// Landing / sign-in page. Reads the session, then shows "Continue with Deezer" or "Open Ragam".
(() => {
  const $ = (id) => document.getElementById(id);
  const cta = $('cta');
  let csrf = '';

  function show(state, message) {
    cta.dataset.state = state;
    $('status').textContent = message || '';
  }

  async function load() {
    try {
      const response = await fetch('/api/session', {credentials: 'same-origin'});
      if (!response.ok) throw new Error('session');
      const session = await response.json();
      csrf = session.csrf;
      $('csrf').value = csrf;
      if (!session.configured) {
        show('out', 'Ragam is not configured yet: add DEEZER_CLIENT_ID to .env.');
        return;
      }
      $('loginBtn').disabled = false;
      if (session.authenticated) show('in', 'You’re signed in to Deezer.');
      else show('out', 'Sign in with your Deezer account to start.');
    } catch {
      show('out', 'Couldn’t reach Ragam. Is the server running?');
    }
  }

  $('loginForm').addEventListener('submit', () => {
    $('loginBtn').disabled = true;
    $('status').textContent = 'Opening Deezer…';
  });

  $('logoutBtn').addEventListener('click', async () => {
    $('logoutBtn').disabled = true;
    try {
      await fetch('/logout', {method: 'POST', credentials: 'same-origin', headers: {'X-CSRF-Token': csrf}});
    } catch { /* the reload shows the real state */ }
    location.reload();
  });

  load();
})();
