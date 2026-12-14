// Navigation island (Phase F4).
// Enhances the responsive masthead: closes the mobile menu on Escape via
// Bootstrap's Collapse API and returns focus to the toggle button.

export function init(root) {
  if (!root) return;

  const toggle = root.querySelector('[data-bs-toggle="collapse"]');
  const collapse = root.querySelector('.navbar-collapse');
  if (!toggle || !collapse) return;

  collapse.addEventListener('hidden.bs.collapse', () => {
    if (document.activeElement && collapse.contains(document.activeElement)) {
      toggle.focus();
    }
  });

  root.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape') return;
    if (!collapse.classList.contains('show')) return;

    if (window.bootstrap && window.bootstrap.Collapse) {
      window.bootstrap.Collapse.getOrCreateInstance(collapse).hide();
    } else {
      collapse.classList.remove('show');
      toggle.setAttribute('aria-expanded', 'false');
    }
    toggle.focus();
  });
}
