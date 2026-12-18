// Shared JS-island bootstrap (Phase F4).
// Imports each island and initializes it against its root element.

import { init as initNav } from './nav.js';
import { init as initToast } from './toast.js';
import { init as initConfirm } from './confirm.js';
import { init as initEditor } from './editor.js';
import { init as initTagChips } from './tag-chips.js';
import { initDrafts } from './drafts.js';
import { initTheme } from './theme.js';
import { init as initUploads } from './upload.js';
import { init as initPalette } from './palette.js';
import { init as initLinker } from './linker.js';
import { init as initFocusEditor } from './focus-editor.js';
import { initTracking } from './track.js';

function bootstrap() {
  const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content;
  document.body.addEventListener('htmx:configRequest', (event) => {
    if (csrfToken) event.detail.headers['X-CSRFToken'] = csrfToken;
  });

  document.body.addEventListener('milestone-seen', (event) => {
    const id = event.detail?.id;
    if (id) document.querySelector(`[data-milestone-toast="${id}"]`)?.remove();
  });
  document.body.addEventListener('click', async (event) => {
    const button = event.target.closest('[data-ai-copy]');
    if (!button) return;
    const source = document.querySelector(button.dataset.aiCopy);
    const status = button.parentElement.querySelector('[data-ai-copy-status]');
    if (!source || !navigator.clipboard?.writeText) {
      if (status) status.textContent = button.dataset.copyUnavailable || '';
      return;
    }
    try {
      await navigator.clipboard.writeText(source.innerText.trim());
      button.textContent = button.dataset.copiedLabel || '';
      if (status) status.textContent = button.dataset.copiedLabel || '';
    } catch {
      if (status) status.textContent = button.dataset.copyUnavailable || '';
    }
  });
  document.body.addEventListener('htmx:afterSwap', (event) => {
    const target = event.detail?.target || event.target;
    if (!(target instanceof Element)) return;
    const focusTarget = target.querySelector('[data-autofocus]') || target;
    if (typeof focusTarget.focus !== 'function') return;
    if (!focusTarget.hasAttribute('tabindex') && focusTarget.tabIndex < 0) {
      focusTarget.setAttribute('tabindex', '-1');
    }
    focusTarget.focus({ preventScroll: true });
  });

  document.body.addEventListener('item-deleted', (event) => {
    const { undoUrl, label, undoLabel, dismissLabel, regionLabel } = event.detail || {};
    if (!undoUrl || !label || !undoLabel || !dismissLabel || !regionLabel) return;
    let root = document.querySelector('[data-toast-root]');
    if (!root) {
      root = document.createElement('div');
      root.className = 'mf-toasts';
      root.dataset.toastRoot = '';
      root.setAttribute('role', 'region');
      root.setAttribute('aria-label', regionLabel);
      root.setAttribute('aria-live', 'polite');
      root.setAttribute('aria-atomic', 'false');
      document.body.prepend(root);
      initToast(root, document.getElementById('main-content'));
    }
    const toast = document.createElement('div');
    toast.className = 'mf-toast mf-toast--success mf-trash-undo-toast';
    toast.setAttribute('role', 'status');
    toast.dataset.toastItem = '';
    const text = document.createElement('span');
    text.textContent = label || 'Moved to trash.';
    const form = document.createElement('form');
    form.method = 'post';
    form.action = undoUrl;
    const csrf = document.createElement('input');
    csrf.type = 'hidden';
    csrf.name = 'csrfmiddlewaretoken';
    csrf.value = csrfToken || '';
    const undo = document.createElement('button');
    undo.type = 'submit';
    undo.className = 'mf-btn mf-btn--secondary mf-btn--sm';
    undo.textContent = undoLabel;
    form.append(csrf, undo);
    const dismiss = document.createElement('button');
    dismiss.type = 'button';
    dismiss.className = 'mf-alert__dismiss';
    dismiss.setAttribute('aria-label', dismissLabel);
    dismiss.dataset.toastDismiss = '';
    dismiss.textContent = '×';
    toast.append(text, form, dismiss);
    root.append(toast);
    window.setTimeout(() => {
      const restoreFocus = toast.contains(document.activeElement);
      toast.remove();
      if (restoreFocus) document.getElementById('main-content')?.focus();
    }, 10000);
  });

  const main = document.getElementById('main-content');
  document.querySelectorAll('[data-nav-root]').forEach((el) => initNav(el));
  document.querySelectorAll('[data-toast-root]').forEach((el) => initToast(el, main));
  initConfirm(document.body);
  document.querySelectorAll('[data-editor-root]').forEach((el) => initEditor(el));
  document.querySelectorAll('[data-focus-editor]').forEach((el) => initFocusEditor(el));
  document.querySelectorAll('textarea[data-link-target-url]').forEach((el) => initLinker(el));
  document.querySelectorAll('[data-tag-editor]').forEach((el) => initTagChips(el));
  initUploads(document);
  initDrafts();
  initTheme();
  initPalette(document);
  initTracking(document);
  document.body.addEventListener('htmx:afterSwap', () => initTracking(document));
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', bootstrap);
} else {
  bootstrap();
}
