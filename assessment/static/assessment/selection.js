const selection = () => {
  const text = window.getSelection()?.toString().trim();
  if (!text) return;
  const noteBody = window.getSelection()?.anchorNode?.parentElement?.closest('.mf-entry__body');
  const article = noteBody?.closest('.mf-entry');
  const maker = article?.querySelector('[data-card-maker]');
  const form = maker?.querySelector('[data-card-selection-form]');
  const front = form?.querySelector('[data-card-front]');
  const status = form?.querySelector('[data-card-selection-status]');
  if (!maker || !front) return;
  front.value = text;
  maker.open = true;
  if (status) status.textContent = status.dataset.selectionConfirmed || '';
};

document.addEventListener('mouseup', selection);
document.addEventListener('keyup', (event) => {
  if (event.key === 'Shift' || event.key.startsWith('Arrow')) selection();
});
