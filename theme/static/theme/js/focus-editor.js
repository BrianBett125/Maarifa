// Accessible editor controls: Markdown insertion, word stats, split preview,
// keyboard help, and a distraction reduced writing view.
export function init(root) {
  if (!root) return;
  const form = root.closest('form');
  const textarea = form?.querySelector('#id_body_markdown');
  const controls = root.querySelector('[data-editor-controls]');
  if (!textarea || !controls) return;

  controls.hidden = false;
  const preview = form.querySelector('[data-editor-root]');
  const split = form.querySelector('[data-editor-split-root]');
  const wordCount = root.querySelector('[data-word-count]');
  const readingTime = root.querySelector('[data-reading-time]');
  const focusButton = root.querySelector('[data-editor-focus]');
  const splitButton = root.querySelector('[data-editor-split]');
  const help = form.querySelector('[data-editor-help-dialog]');

  function updateStats() {
    const words = textarea.value.trim().match(/\S+/g)?.length || 0;
    if (wordCount) wordCount.textContent = String(words);
    if (readingTime) readingTime.textContent = String(Math.max(1, Math.ceil(words / 200)));
  }

  function insert(before, after = before) {
    const start = textarea.selectionStart;
    const end = textarea.selectionEnd;
    const selected = textarea.value.slice(start, end);
    const content = selected || 'text';
    textarea.setRangeText(`${before}${content}${after}`, start, end, 'select');
    if (!selected) textarea.setSelectionRange(start + before.length, start + before.length + content.length);
    textarea.dispatchEvent(new Event('input', { bubbles: true }));
    textarea.focus();
  }

  root.querySelectorAll('[data-format]').forEach((button) => {
    button.addEventListener('click', () => {
      const format = button.dataset.format;
      if (format === 'heading') {
        const start = textarea.selectionStart;
        const lineStart = textarea.value.lastIndexOf('\n', start - 1) + 1;
        textarea.setRangeText('## ', lineStart, lineStart, 'preserve');
        textarea.dispatchEvent(new Event('input', { bubbles: true }));
        textarea.focus();
        return;
      }
      const marker = format === 'bold' ? '**' : format === 'italic' ? '*' : '`';
      insert(marker);
    });
  });

  textarea.addEventListener('keydown', (event) => {
    if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
    const key = event.key.toLowerCase();
    if (key === 'b' || key === 'i') {
      event.preventDefault();
      insert(key === 'b' ? '**' : '*');
    }
  });
  textarea.addEventListener('input', updateStats);
  updateStats();

  focusButton?.addEventListener('click', () => {
    const active = document.body.classList.toggle('mf-focus-mode');
    focusButton.setAttribute('aria-pressed', String(active));
    focusButton.textContent = active ? focusButton.dataset.exitFocusLabel : focusButton.dataset.focusLabel;
    if (active) textarea.focus();
  });
  splitButton?.addEventListener('click', () => {
    if (!preview || !split) return;
    const hidden = !preview.hidden;
    preview.hidden = hidden;
    split.classList.toggle('mf-split--editor-only', hidden);
    splitButton.setAttribute('aria-pressed', String(!hidden));
    splitButton.textContent = hidden ? splitButton.dataset.showPreviewLabel : splitButton.dataset.hidePreviewLabel;
  });
  root.querySelector('[data-editor-help]')?.addEventListener('click', () => help?.showModal());
  root.querySelector('[data-editor-help-close]')?.addEventListener('click', () => help?.close());
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && document.body.classList.contains('mf-focus-mode')) {
      document.body.classList.remove('mf-focus-mode');
      focusButton?.setAttribute('aria-pressed', 'false');
      if (focusButton) focusButton.textContent = focusButton.dataset.focusLabel;
    }
  });
}
