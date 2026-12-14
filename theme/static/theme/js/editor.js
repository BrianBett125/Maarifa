// Markdown preview island (Phase 15, extracted in Phase F4).
// Debounces input, cancels stale in-flight requests with AbortController, and
// announces state transitions via a separate ARIA live region.

export function init(root) {
  if (!root) return;

  const form = root.closest('form');
  const textarea = form && form.querySelector('#id_body_markdown');
  const preview = root.querySelector('#entry-preview');
  const status = root.querySelector('#entry-preview-status');
  const emptyHint = root.querySelector('#entry-preview-empty');
  if (!textarea || !preview || !status || !emptyHint) return;

  // Scope the CSRF token to the form this textarea belongs to.
  const tokenInput = form.querySelector('[name=csrfmiddlewaretoken]');
  if (!tokenInput) return;

  const endpoint = preview.getAttribute('data-preview-url') || root.getAttribute('data-preview-url');
  if (!endpoint) return;

  let timer = null;
  let seq = 0;
  let inflight = null;
  // Only speak on a transition, so a burst of successful renders does not
  // re-announce "Preview updated." on every pause.
  let state = 'empty';

  function announce(next, message) {
    if (next === state) return;
    state = next;
    status.textContent =
      next === 'error' ? message : next === 'ok' ? 'Preview updated.' : '';
  }

  function render() {
    const id = ++seq;
    const body = textarea.value;
    if (inflight) {
      inflight.abort();
      inflight = null;
    }
    if (!body.trim()) {
      preview.replaceChildren(emptyHint);
      announce('empty');
      return;
    }

    inflight = new AbortController();

    fetch(endpoint, {
      method: 'POST',
      signal: inflight.signal,
      headers: {
        'X-CSRFToken': tokenInput.value,
        'X-Requested-With': 'XMLHttpRequest',
      },
      body: new URLSearchParams({ body_markdown: body }),
    })
      .then((response) =>
        response.json().then((data) => ({ ok: response.ok, data }))
      )
      .then((result) => {
        if (id !== seq) return;
        if (result.ok) {
          // Server-sanitized HTML (Phase 13 core.rendering).
          preview.innerHTML = result.data.html;
          announce('ok');
        } else {
          const message = result.data.error || 'Preview unavailable.';
          preview.textContent = message;
          announce('error', message);
        }
      })
      .catch((error) => {
        if (error && error.name === 'AbortError') return;
        if (id !== seq) return;
        preview.textContent = 'Preview unavailable.';
        announce('error', 'Preview unavailable.');
      });
  }

  textarea.addEventListener('input', () => {
    clearTimeout(timer);
    timer = setTimeout(render, 400);
  });
  render();
}
