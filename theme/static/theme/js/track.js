const IDLE_AFTER_MS = 60_000;

let stopTracking = null;
const openedEntries = new Set();

function createEventId() {
  return globalThis.crypto?.randomUUID?.() || null;
}

function send(endpoint, entryId, kind, csrfToken, durationSeconds = null) {
  const eventId = createEventId();
  if (!eventId || !csrfToken) return;
  const body = new URLSearchParams({
    csrfmiddlewaretoken: csrfToken,
    kind,
    entry_id: entryId,
    event_id: eventId,
  });
  if (durationSeconds !== null) body.set('duration_s', String(durationSeconds));
  if (navigator.sendBeacon?.(endpoint, body)) return;
  fetch(endpoint, {
    method: 'POST',
    body,
    credentials: 'same-origin',
    keepalive: true,
    headers: { 'X-CSRFToken': csrfToken },
  }).catch(() => {});
}

export function initTracking(root = document) {
  stopTracking?.();
  stopTracking = null;
  const cards = root.querySelectorAll
    ? [...root.querySelectorAll('[data-analytics-entry]')]
    : [];
  if (!cards.length) return;

  const endpoint = cards[0].dataset.analyticsBeaconUrl;
  const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content;
  const minimum = Math.max(1, Number(cards[0].dataset.analyticsMinSeconds) || 30);
  const maximum = Math.max(minimum, Number(cards[0].dataset.analyticsMaxSeconds) || 1800);
  if (!endpoint || !csrfToken || !('IntersectionObserver' in window)) return;

  const visible = new Map();
  const ratios = new IntersectionObserver((entries) => {
    for (const entry of entries) {
      if (entry.isIntersecting) visible.set(entry.target, entry.intersectionRatio);
      else visible.delete(entry.target);
    }
    selectCurrent();
  }, { threshold: [0.25, 0.5, 0.75] });
  cards.forEach((card) => ratios.observe(card));

  let current = null;
  let startedAt = null;
  let lastActivity = performance.now();
  let idleTimer = null;

  function settle() {
    if (!current || startedAt === null) return;
    // Count only through the idle grace period after the last real interaction.
    // This preserves a long active reading session while preventing a suspended
    // or abandoned tab from counting the time it stayed open.
    const endAt = Math.min(performance.now(), lastActivity + IDLE_AFTER_MS);
    const seconds = Math.max(0, Math.floor((endAt - startedAt) / 1000));
    startedAt = null;
    if (seconds < minimum) return;
    const entryId = current.dataset.analyticsEntry;
    send(endpoint, entryId, 'study.time', csrfToken, Math.min(seconds, maximum));
  }

  function selectCurrent() {
    const winner = [...visible.entries()]
      .sort((left, right) => right[1] - left[1])[0]?.[0] || null;
    const active = document.visibilityState === 'visible'
      && performance.now() - lastActivity < IDLE_AFTER_MS;
    if (winner !== current) {
      settle();
      current = winner;
      const entryId = current?.dataset.analyticsEntry;
      if (entryId && !openedEntries.has(entryId)) {
        openedEntries.add(entryId);
        send(endpoint, entryId, 'entry.opened', csrfToken);
      }
      startedAt = active && current ? performance.now() : null;
      return;
    }
    if (!active) settle();
    else if (current && startedAt === null) startedAt = performance.now();
  }

  function activity() {
    if (startedAt !== null && performance.now() - lastActivity >= IDLE_AFTER_MS) {
      settle();
    }
    lastActivity = performance.now();
    selectCurrent();
  }

  function onVisibilityChange() {
    selectCurrent();
  }

  function onPageHide() {
    settle();
    startedAt = null;
  }

  for (const eventName of ['pointerdown', 'keydown', 'touchstart', 'scroll']) {
    document.addEventListener(eventName, activity, { passive: true });
  }
  document.addEventListener('visibilitychange', onVisibilityChange);
  window.addEventListener('pagehide', onPageHide);
  idleTimer = window.setInterval(selectCurrent, 5000);

  stopTracking = () => {
    settle();
    ratios.disconnect();
    visible.clear();
    for (const eventName of ['pointerdown', 'keydown', 'touchstart', 'scroll']) {
      document.removeEventListener(eventName, activity);
    }
    document.removeEventListener('visibilitychange', onVisibilityChange);
    window.removeEventListener('pagehide', onPageHide);
    window.clearInterval(idleTimer);
  };
}
