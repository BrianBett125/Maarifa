const OPTIONS = ['system', 'light', 'dark'];

function resolvedTheme(preference) {
  if (preference !== 'system') return preference;
  return window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

function applyTheme(preference, root) {
  root.dataset.themePreference = preference;
  root.dataset.theme = resolvedTheme(preference);
  document.querySelectorAll('[data-theme-toggle]').forEach((button) => {
    button.textContent = `Theme: ${preference}`;
  });
  if (root.dataset.authenticated !== 'true') {
    try { localStorage.setItem('mf:theme', preference); } catch { /* storage can be disabled */ }
  }
}

export function initTheme(root = document.documentElement) {
  const initial = OPTIONS.includes(root.dataset.themePreference)
    ? root.dataset.themePreference
    : 'system';
  applyTheme(initial, root);
  let previous = initial;

  document.querySelectorAll('[data-theme-toggle]').forEach((button) => {
    button.addEventListener('click', () => {
      previous = root.dataset.themePreference || initial;
      const next = OPTIONS[(OPTIONS.indexOf(previous) + 1) % OPTIONS.length];
      const form = button.closest('[data-theme-form]');
      const field = form?.querySelector('[data-theme-value]');
      if (field) field.value = next;
      applyTheme(next, root);
    });
  });

  document.body.addEventListener('theme-changed', (event) => {
    if (OPTIONS.includes(event.detail?.theme)) applyTheme(event.detail.theme, root);
  });
  document.body.addEventListener('htmx:responseError', (event) => {
    if (event.detail?.elt?.closest?.('[data-theme-form]')) applyTheme(previous, root);
  });

  const media = window.matchMedia?.('(prefers-color-scheme: dark)');
  media?.addEventListener?.('change', () => {
    if (root.dataset.themePreference === 'system') applyTheme('system', root);
  });

  const offer = document.querySelector('[data-timezone-offer]');
  const timezoneField = document.querySelector('#id_timezone');
  if (offer && timezoneField && offer.dataset.defaultOffer === 'true') {
    try {
      const dismissed = localStorage.getItem('mf:timezone-offer-dismissed');
      const detected = Intl.DateTimeFormat().resolvedOptions().timeZone;
      if (detected && detected !== timezoneField.value && !dismissed) {
        offer.querySelector('[data-detected-timezone]').textContent = detected;
        offer.hidden = false;
      }
    } catch { /* detection is optional and never blocks settings */ }
    offer.querySelector('[data-use-detected-timezone]')?.addEventListener('click', () => {
      const detected = Intl.DateTimeFormat().resolvedOptions().timeZone;
      if (!detected) return;
      timezoneField.value = detected;
      timezoneField.dispatchEvent(new Event('input', { bubbles: true }));
      offer.hidden = true;
    });
    offer.querySelector('[data-dismiss-timezone-offer]')?.addEventListener('click', () => {
      offer.hidden = true;
      try { localStorage.setItem('mf:timezone-offer-dismissed', '1'); } catch { /* optional */ }
    });
  }
}
