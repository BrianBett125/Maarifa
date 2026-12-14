// Destructive confirmation dialog island (Phase F4).
// Wires `[data-confirm-trigger]` controls to open a native <dialog> via
// `showModal()` and populates its prompt/action from data attributes.

export function init(root) {
  if (!root) return;

  const dialogs = root.querySelectorAll('[data-confirm-dialog]');
  if (!dialogs.length) return;

  let lastTrigger = null;

  dialogs.forEach((dlg) => {
    const msgEl = dlg.querySelector('[data-confirm-message]');
    const formEl = dlg.querySelector('[data-confirm-form]');
    dlg.dataset.defaultMessage = msgEl ? msgEl.textContent : '';
    dlg.dataset.defaultAction = formEl ? formEl.getAttribute('action') || '' : '';

    dlg.addEventListener('close', () => {
      if (lastTrigger && typeof lastTrigger.focus === 'function') {
        lastTrigger.focus();
        lastTrigger = null;
      }
    });
  });

  root.addEventListener('click', (event) => {
    const cancelBtn = event.target.closest('[data-confirm-cancel]');
    if (cancelBtn && root.contains(cancelBtn)) {
      const dlg = cancelBtn.closest('[data-confirm-dialog]');
      if (dlg && typeof dlg.close === 'function') {
        dlg.close();
      }
      return;
    }

    const trigger = event.target.closest('[data-confirm-trigger]');
    if (!trigger || !root.contains(trigger)) return;

    const targetId = trigger.getAttribute('data-confirm-target');
    const targetDialog = targetId
      ? root.querySelector(`#${CSS.escape(targetId)}`)
      : dialogs[0];
    if (!targetDialog || typeof targetDialog.showModal !== 'function') return;

    event.preventDefault();
    lastTrigger = trigger;

    const targetMessage = targetDialog.querySelector('[data-confirm-message]');
    const targetForm = targetDialog.querySelector('[data-confirm-form]');

    const msg = trigger.getAttribute('data-confirm-message');
    if (targetMessage) {
      targetMessage.textContent =
        msg !== null ? msg : targetDialog.dataset.defaultMessage || '';
    }

    const action = trigger.getAttribute('data-confirm-action');
    if (targetForm) {
      targetForm.setAttribute(
        'action',
        action !== null ? action : targetDialog.dataset.defaultAction || ''
      );
    }

    targetDialog.showModal();
  });
}
