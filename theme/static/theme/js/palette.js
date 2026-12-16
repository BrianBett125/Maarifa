const STORAGE_KEY = 'mf:recent-searches';

export function init(root = document) {
  const dialog = root.querySelector('[data-palette]');
  if (!dialog || dialog.dataset.initialized) return;
  dialog.dataset.initialized = 'true';
  const input = dialog.querySelector('#palette-query');
  const results = dialog.querySelector('#palette-results');
  const recent = dialog.querySelector('[data-recent-searches]');
  const list = dialog.querySelector('[data-recent-list]');
  let active = -1;

  const options = () => [...dialog.querySelectorAll('[role="option"]')];
  const select = (index) => {
    const items = options();
    if (!items.length) return;
    active = (index + items.length) % items.length;
    items.forEach((item, i) => item.setAttribute('aria-selected', String(i === active)));
    input.setAttribute('aria-activedescendant', items[active].id);
    items[active].scrollIntoView({ block: 'nearest' });
  };
  const readRecent = () => {
    try { return JSON.parse(localStorage.getItem(STORAGE_KEY) || '[]').filter((v) => typeof v === 'string').slice(0, 5); }
    catch (_) { return []; }
  };
  const renderRecent = () => {
    list.replaceChildren();
    const values = readRecent();
    recent.hidden = values.length === 0;
    values.forEach((value) => {
      const li = document.createElement('li');
      const button = document.createElement('button');
      button.type = 'button'; button.className = 'mf-btn mf-btn--secondary mf-btn--sm'; button.textContent = value;
      button.addEventListener('click', () => { input.value = value; input.dispatchEvent(new Event('input', { bubbles: true })); input.focus(); });
      li.append(button); list.append(li);
    });
  };
  const open = () => {
    if (!dialog.open) dialog.showModal();
    input.focus(); input.select(); renderRecent();
  };
  const saveSearch = () => {
    const value = input.value.trim();
    if (value.length < 2) return;
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify([value, ...readRecent().filter((item) => item !== value)].slice(0, 5))); }
    catch (_) {}
  };
  root.querySelectorAll('[data-palette-open]').forEach((el) => el.addEventListener('click', (event) => { event.preventDefault(); open(); }));
  document.addEventListener('keydown', (event) => {
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') { event.preventDefault(); open(); return; }
    if (event.key === '/' && !event.metaKey && !event.ctrlKey && !event.altKey && !['INPUT', 'TEXTAREA'].includes(document.activeElement?.tagName) && !document.activeElement?.isContentEditable) { event.preventDefault(); open(); }
    if (!dialog.open) return;
    if (event.key === 'ArrowDown') { event.preventDefault(); select(active + 1); }
    if (event.key === 'ArrowUp') { event.preventDefault(); select(active < 0 ? options().length - 1 : active - 1); }
    if (event.key === 'Enter' && active >= 0 && options()[active]) { event.preventDefault(); saveSearch(); window.location.assign(options()[active].href); }
  });
  input.addEventListener('input', () => { active = -1; input.setAttribute('aria-activedescendant', ''); });
  results.addEventListener('htmx:afterSwap', () => { active = -1; input.setAttribute('aria-activedescendant', ''); });
  input.addEventListener('keydown', (event) => { if (event.key === 'Enter') saveSearch(); });
  dialog.querySelector('[data-clear-recent]')?.addEventListener('click', () => { try { localStorage.removeItem(STORAGE_KEY); } catch (_) {} renderRecent(); });
  dialog.addEventListener('click', (event) => { if (event.target === dialog) dialog.close(); });
}
