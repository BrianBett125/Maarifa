// Navigation island (Phase F4/F11).
// The authenticated workspace rail becomes a mobile drawer; the public
// masthead continues using Bootstrap's collapse component.

export function init(root) {
  if (!root) return;

  const drawerToggle = root.querySelector('[data-nav-toggle]');
  const sidebar = root.querySelector('[data-nav-sidebar]');
  const backdrop = root.querySelector('[data-nav-backdrop]');

  if (drawerToggle && sidebar && backdrop) {
    // Keep this in step with the CSS breakpoint that turns the rail into a drawer.
    const mobile = window.matchMedia('(max-width: 991.98px)');
    root.dataset.navEnhanced = 'true';
    let isOpen = false;

    function syncDrawer(open) {
      isOpen = mobile.matches && open;
      root.classList.toggle('is-open', isOpen);
      document.body.classList.toggle('mf-nav-open', isOpen);
      drawerToggle.setAttribute('aria-expanded', String(isOpen));
      drawerToggle.setAttribute(
        'aria-label',
        isOpen ? 'Close navigation' : 'Open navigation',
      );
      backdrop.hidden = !isOpen;
      sidebar.setAttribute('aria-hidden', String(mobile.matches && !isOpen));
      sidebar.inert = mobile.matches && !isOpen;
    }

    drawerToggle.addEventListener('click', () => {
      syncDrawer(!isOpen);
      if (isOpen) sidebar.querySelector('a[href], button:not(:disabled)')?.focus();
    });
    backdrop.addEventListener('click', () => {
      syncDrawer(false);
      drawerToggle.focus();
    });
    sidebar.addEventListener('click', (event) => {
      if (mobile.matches && event.target.closest('a')) syncDrawer(false);
    });
    root.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && isOpen) {
        syncDrawer(false);
        drawerToggle.focus();
        return;
      }
      if (event.key !== 'Tab' || !isOpen) return;

      const focusable = [...sidebar.querySelectorAll('a[href], button:not(:disabled)')];
      if (!focusable.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    });
    mobile.addEventListener('change', () => syncDrawer(false));
    syncDrawer(false);
    return;
  }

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
