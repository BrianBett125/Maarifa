const splitNames = (value) => value.split(',').map((name) => name.trim()).filter(Boolean);

export function init(root) {
  const input = root.querySelector('[data-tag-input]');
  const list = root.querySelector('[data-tag-chips]');
  const announcement = root.querySelector('[data-tag-announcement]');
  if (!input || !list || input.dataset.tagReady) return;
  input.dataset.tagReady = 'true';

  const hidden = document.createElement('input');
  hidden.type = 'hidden';
  hidden.name = 'tag_names';
  input.name = 'q';
  input.after(hidden);
  let names = splitNames(input.value);
  input.value = '';

  const update = (message = '') => {
    hidden.value = JSON.stringify(names);
    list.replaceChildren();
    names.forEach((name, index) => {
      const item = document.createElement('li');
      item.className = 'mf-chip';
      item.dataset.tagChip = '';
      const text = document.createElement('span');
      text.textContent = name;
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.dataset.tagRemove = '';
      remove.setAttribute('aria-label', `Remove ${name}`);
      remove.textContent = '×';
      remove.addEventListener('click', () => {
        names.splice(index, 1);
        update(`Removed ${name}.`);
        input.focus();
      });
      item.append(text, remove);
      list.append(item);
    });
    if (announcement && message) announcement.textContent = message;
  };

  const addCurrent = () => {
    const value = input.value.trim();
    if (!value) return false;
    const key = value.normalize('NFKC').replace(/\s+/g, ' ').toLocaleLowerCase();
    if (!names.some((name) => name.normalize('NFKC').replace(/\s+/g, ' ').toLocaleLowerCase() === key)) {
      names.push(value);
      update(`Added ${value}.`);
    }
    input.value = '';
    return true;
  };

  input.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' || event.key === ',') {
      if (addCurrent()) event.preventDefault();
    } else if (event.key === 'Backspace' && !input.value && names.length) {
      const removed = names.pop();
      update(`Removed ${removed}.`);
    }
  });
  input.addEventListener('change', addCurrent);
  root.closest('form')?.addEventListener('submit', () => {
    addCurrent();
    hidden.value = JSON.stringify(names);
  });
  update();
}
