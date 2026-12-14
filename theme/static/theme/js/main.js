// Shared JS-island bootstrap (Phase F4).
// Imports each island and initializes it against its root element.

import { init as initNav } from './nav.js';
import { init as initToast } from './toast.js';
import { init as initConfirm } from './confirm.js';
import { init as initEditor } from './editor.js';

function bootstrap() {
  const main = document.getElementById('main-content');
  document.querySelectorAll('[data-nav-root]').forEach((el) => initNav(el));
  document.querySelectorAll('[data-toast-root]').forEach((el) => initToast(el, main));
  initConfirm(document.body);
  document.querySelectorAll('[data-editor-root]').forEach((el) => initEditor(el));
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', bootstrap);
} else {
  bootstrap();
}
