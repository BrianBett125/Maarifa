// Local editor drafts, conflict choices, and shared-computer logout cleanup.
const PREFIX = 'mf:draft:';

export function initDrafts() {
  const expiredKey = `${PREFIX}session-expired`;
  if (document.querySelector('[data-login-page]') && sessionStorage.getItem(expiredKey)) {
    const form = document.querySelector('[data-login-page]');
    const message = document.createElement('p');
    message.className = 'mf-alert mf-alert--warning';
    message.setAttribute('role', 'status');
    message.textContent = 'Session expired. Log in and your draft will be available to restore.';
    form.prepend(message);
  } else {
    sessionStorage.removeItem(expiredKey);
  }
  const params = new URLSearchParams(window.location.search);
  const savedKey = params.get('draft_saved');
  if (savedKey) {
    localStorage.removeItem(PREFIX + savedKey);
    params.delete('draft_saved');
    const query = params.toString();
    history.replaceState(null, '', `${location.pathname}${query ? `?${query}` : ''}${location.hash}`);
  }

  document.querySelectorAll('[data-clear-drafts]').forEach((form) => {
    form.addEventListener('submit', () => {
      Object.keys(localStorage).filter((key) => key.startsWith(PREFIX)).forEach((key) => localStorage.removeItem(key));
      sessionStorage.removeItem(`${PREFIX}session-expired`);
    });
  });

  document.querySelectorAll('[data-draft-form]').forEach((root) => initForm(root));
  document.querySelectorAll('[data-conflict-panel]').forEach((panel) => initConflict(panel));
}

function initForm(root) {
  const form = root.closest('form');
  const body = form?.querySelector('#id_body_markdown');
  const title = form?.querySelector('#id_title');
  const status = root.querySelector('[data-draft-status]');
  const banner = root.querySelector('[data-draft-restore]');
  if (!form || !body || !status || !banner) return;
  const key = PREFIX + root.dataset.draftKey;
  let dirty = false;
  let timer;
  let draft;
  try { draft = JSON.parse(localStorage.getItem(key) || 'null'); } catch { draft = null; }
  const serverTime = Date.parse(root.dataset.serverUpdatedAt || '') || 0;
  if (draft && Number(draft.savedAt) > serverTime) banner.hidden = false;

  function save() {
    const value = { body: body.value, title: title?.value || '', savedAt: Date.now(), baseUpdatedAt: root.dataset.serverUpdatedAt || '' };
    try {
      localStorage.setItem(key, JSON.stringify(value));
      const time = new Date(value.savedAt).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
      status.textContent = `Saved locally ${time}`;
    } catch { status.textContent = 'Local draft could not be saved'; }
  }
  [body, title].filter(Boolean).forEach((field) => field.addEventListener('input', () => {
    dirty = true;
    clearTimeout(timer);
    timer = setTimeout(save, Math.max(1, Number(root.dataset.autosaveSeconds) || 5) * 1000);
  }));
  form.addEventListener('submit', () => {
    clearTimeout(timer);
    save();
    sessionStorage.setItem(`${PREFIX}session-expired`, '1');
    dirty = false;
  });
  window.addEventListener('beforeunload', (event) => {
    if (!dirty) return;
    event.preventDefault();
    event.returnValue = '';
  });
  root.querySelector('[data-draft-restore-button]')?.addEventListener('click', () => {
    if (!draft) return;
    body.value = draft.body || '';
    if (title) title.value = draft.title || '';
    body.dispatchEvent(new Event('input', { bubbles: true }));
    title?.dispatchEvent(new Event('input', { bubbles: true }));
    banner.hidden = true;
    dirty = true;
  });
  root.querySelector('[data-draft-discard]')?.addEventListener('click', () => {
    localStorage.removeItem(key);
    banner.hidden = true;
    status.textContent = 'Local draft discarded';
  });
}

function initConflict(panel) {
  const form = panel.closest('form');
  const body = form?.querySelector('#id_body_markdown');
  const title = form?.querySelector('#id_title');
  const latestBody = panel.querySelector('.mf-conflict-columns > div:nth-child(2) pre')?.textContent || '';
  const mineBody = panel.querySelector('.mf-conflict-columns > div:nth-child(1) pre')?.textContent || '';
  const latestTitle = panel.dataset.latestTitle || '';
  panel.querySelector('[data-use-latest]')?.addEventListener('click', () => {
    if (body) body.value = latestBody;
    if (title) title.value = latestTitle;
    form?.querySelector('[name="version"]')?.setAttribute('value', panel.dataset.latestVersion || '');
    body?.dispatchEvent(new Event('input', { bubbles: true }));
    title?.dispatchEvent(new Event('input', { bubbles: true }));
    panel.hidden = true;
  });
  panel.querySelector('[data-copy-mine]')?.addEventListener('click', async () => {
    try {
      const mineTitle = title?.value ? `${title.value}\n\n` : '';
      await navigator.clipboard.writeText(`${mineTitle}${mineBody}`);
    } catch { /* clipboard may be unavailable */ }
  });
}
