// Toast notification island (Phase F4).
// Wires dismiss buttons inside the Django messages toast region and preserves
// keyboard focus when a toast is removed.

export function init(root, fallbackFocus = null) {
  if (!root) return;

  function dismissToast(toast) {
    const sibling =
      toast.nextElementSibling || toast.previousElementSibling;
    const nextFocus =
      (sibling && sibling.querySelector('[data-toast-dismiss]')) ||
      fallbackFocus;

    toast.remove();
    if (nextFocus && typeof nextFocus.focus === 'function') {
      nextFocus.focus();
    }
  }

  root.addEventListener('click', (event) => {
    const button = event.target.closest('[data-toast-dismiss]');
    if (!button || !root.contains(button)) return;

    const toast = button.closest('[data-toast-item]');
    if (toast) {
      dismissToast(toast);
    }
  });

  root.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape') return;
    const toast = event.target.closest('[data-toast-item]');
    if (toast && root.contains(toast)) {
      dismissToast(toast);
    }
  });
}
