// Keyboard accessible [[ target picker. The textarea remains usable without JS.
export function init(textarea) {
  const endpoint = textarea?.dataset.linkTargetUrl;
  if (!endpoint) return;

  const panel = document.createElement('div');
  panel.className = 'mf-link-picker';
  panel.hidden = true;
  textarea.insertAdjacentElement('afterend', panel);
  const listId = `link-picker-${Math.random().toString(36).slice(2)}`;
  textarea.setAttribute('aria-haspopup', 'listbox');
  textarea.setAttribute('aria-autocomplete', 'list');
  textarea.setAttribute('aria-controls', listId);
  let timer;
  let active = -1;

  function close() {
    panel.hidden = true;
    textarea.removeAttribute('aria-activedescendant');
    active = -1;
  }

  function query() {
    const caret = textarea.selectionStart;
    const prefix = textarea.value.slice(0, caret);
    const start = prefix.lastIndexOf('[[');
    if (start < 0 || prefix.slice(start).includes(']]')) return close();
    const term = prefix.slice(start + 2);
    if (term.length > 100) return close();
    window.clearTimeout(timer);
    timer = window.setTimeout(async () => {
      const url = new URL(endpoint, window.location.href);
      url.searchParams.set('q', term);
      try {
        const response = await fetch(url, { headers: { 'X-Requested-With': 'XMLHttpRequest' } });
        if (!response.ok) return close();
        panel.innerHTML = await response.text();
        const list = panel.querySelector('[role=listbox]');
        if (list) list.id = listId;
        panel.hidden = false;
        active = -1;
        textarea.removeAttribute('aria-activedescendant');
      } catch (_error) {
        close();
      }
    }, 150);
  }

  panel.addEventListener('click', (event) => {
    const option = event.target.closest('[data-link-kind][data-link-id]');
    if (!option) return;
    const caret = textarea.selectionStart;
    const start = textarea.value.slice(0, caret).lastIndexOf('[[');
    if (start < 0) return close();
    const following = textarea.value.indexOf(']]', caret);
    const end = following < 0 ? caret : following + 2;
    const token = `[[${option.dataset.linkKind}:${option.dataset.linkId}]]`;
    textarea.setRangeText(token, start, end, 'end');
    textarea.dispatchEvent(new Event('input', { bubbles: true }));
    textarea.focus();
    close();
  });

  textarea.addEventListener('input', query);
  textarea.addEventListener('keydown', (event) => {
    if (panel.hidden) return;
    const options = [...panel.querySelectorAll('[data-link-kind][data-link-id]')];
    if (event.key === 'Escape') {
      event.preventDefault();
      close();
    } else if (event.key === 'ArrowDown' && options.length) {
      event.preventDefault();
      active = active < 0 ? 0 : (active + 1) % options.length;
      textarea.setAttribute('aria-activedescendant', options[active].id);
    } else if (event.key === 'ArrowUp' && options.length) {
      event.preventDefault();
      active = active <= 0 ? options.length - 1 : active - 1;
      textarea.setAttribute('aria-activedescendant', options[active].id);
    } else if (event.key === 'Enter' && active >= 0 && options[active]) {
      event.preventDefault();
      options[active].click();
    }
  });
  panel.addEventListener('keydown', (event) => {
    const options = [...panel.querySelectorAll('[data-link-kind][data-link-id]')];
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      active = (active + (event.key === 'ArrowDown' ? 1 : -1) + options.length) % options.length;
      options[active]?.focus();
    } else if (event.key === 'Enter' && active >= 0 && options[active]) {
      event.preventDefault();
      options[active].click();
    } else if (event.key === 'Escape') {
      close();
      textarea.focus();
    }
  });
  document.addEventListener('click', (event) => {
    if (event.target !== textarea && !panel.contains(event.target)) close();
  });
}
