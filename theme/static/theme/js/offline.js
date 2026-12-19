const DB_PREFIX = 'maarifa-offline-v1-';
const RECORDS = 'records';
const QUEUE = 'operations';
const DEVICE_KEY = 'mf:offline-device';
const ACCOUNT_KEY = 'mf:offline-account';
let accountReady = Promise.resolve();
const openConnections = new Set();

function dbName() {
  return `${DB_PREFIX}${document.documentElement.dataset.userKey}`;
}

function openDb() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(dbName(), 1);
    request.onupgradeneeded = () => {
      request.result.createObjectStore(RECORDS, { keyPath: 'id' });
      request.result.createObjectStore(QUEUE, { keyPath: 'client_op_id' });
    };
    request.onsuccess = () => {
      const db = request.result;
      openConnections.add(db);
      db.onversionchange = () => closeDb(db);
      resolve(db);
    };
    request.onerror = () => reject(request.error);
  });
}

function closeDb(db) {
  db.close();
  openConnections.delete(db);
}

async function clearAppCaches() {
  if (!('caches' in window)) return;
  const names = await caches.keys();
  await Promise.all(names.filter((name) => name.startsWith('maarifa-')).map((name) => caches.delete(name)));
}

function deleteDatabase(name) {
  return new Promise((resolve, reject) => {
    let blockedTimer;
    const request = indexedDB.deleteDatabase(name);
    request.onsuccess = () => { clearTimeout(blockedTimer); resolve(); };
    request.onerror = () => { clearTimeout(blockedTimer); reject(request.error); };
    request.onblocked = () => {
      blockedTimer ||= setTimeout(() => reject(new Error('Offline database is still open in another tab.')), 5000);
    };
  });
}

async function run(storeName, mode, action) {
  const db = await openDb();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(storeName, mode);
    let request;
    try { request = action(tx.objectStore(storeName)); } catch (error) { closeDb(db); reject(error); return; }
    tx.oncomplete = () => { closeDb(db); resolve(request?.result); };
    tx.onerror = tx.onabort = () => { closeDb(db); reject(tx.error); };
  });
}

export async function clearOfflineData() {
  const name = dbName();
  await deleteDatabase(name);
  await clearAppCaches();
  navigator.serviceWorker?.controller?.postMessage('clear-all');
  localStorage.removeItem(DEVICE_KEY);
  localStorage.removeItem(ACCOUNT_KEY);
}

async function clearPreviousAccount(current) {
  const previous = localStorage.getItem(ACCOUNT_KEY);
  if (previous && previous !== current) {
    await deleteDatabase(`${DB_PREFIX}${previous}`);
    await clearAppCaches();
  }
  localStorage.setItem(ACCOUNT_KEY, current);
}

export async function saveSnapshot(entry, limit = 20) {
  if (!entry?.id || typeof entry.body_markdown !== 'string') return;
  await accountReady;
  await run(RECORDS, 'readwrite', (store) => store.put({ ...entry, opened_at: Date.now() }));
  const db = await openDb();
  const all = await new Promise((resolve, reject) => {
    const request = db.transaction(RECORDS).objectStore(RECORDS).getAll();
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  closeDb(db);
  await Promise.all(all.sort((a, b) => b.opened_at - a.opened_at).slice(Math.max(0, limit)).map((entry) =>
    run(RECORDS, 'readwrite', (store) => store.delete(entry.id))));
}

function makeDeviceId() {
  let id = localStorage.getItem(DEVICE_KEY);
  if (!id) { id = createId(); localStorage.setItem(DEVICE_KEY, id); }
  return id;
}

function createId() {
  if (crypto.randomUUID) return crypto.randomUUID();
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = [...bytes].map((value) => value.toString(16).padStart(2, '0')).join('');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

async function queueOperation(payload, baseVersion = null) {
  await accountReady;
  const operation = { client_op_id: createId(), base_version: baseVersion, payload };
  await run(QUEUE, 'readwrite', (store) => store.add(operation));
  window.dispatchEvent(new CustomEvent('offline-queue-changed'));
  return operation;
}

async function loadQueue() {
  const db = await openDb();
  const operations = await new Promise((resolve, reject) => {
    const request = db.transaction(QUEUE).objectStore(QUEUE).getAll();
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  closeDb(db);
  return operations;
}

async function updateQueueCount() {
  const node = document.querySelector('[data-offline-queue-count]');
  if (!node) return;
  const count = (await loadQueue()).length;
  node.textContent = count ? `${count} change${count === 1 ? '' : 's'} waiting to sync.` : '';
  const status = document.querySelector('[data-offline-status]');
  const install = document.querySelector('[data-install-app]');
  if (status && count) status.hidden = false;
  else if (status && navigator.onLine && install?.hidden !== false && status.dataset.conflicts !== 'true') status.hidden = true;
}

async function syncQueue() {
  if (!navigator.onLine) return;
  await accountReady;
  const operations = await loadQueue();
  if (!operations.length) return;
  const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content;
  if (!csrfToken) return;
  for (let offset = 0; offset < operations.length; offset += 10) {
    const batch = operations.slice(offset, offset + 10);
    const response = await fetch('/sync/', {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
      body: JSON.stringify({ device_id: makeDeviceId(), operations: batch }),
    });
    if (!response.ok) throw new Error(`Sync failed (${response.status})`);
    const data = await response.json();
    const settled = new Set(data.results.filter((result) => result.status !== 'rejected').map((result) => result.client_op_id));
    await Promise.all([...settled].map((id) => run(QUEUE, 'readwrite', (store) => store.delete(id))));
    window.dispatchEvent(new CustomEvent('offline-sync-complete', { detail: data }));
  }
  window.dispatchEvent(new CustomEvent('offline-queue-changed'));
}

async function renderSavedEntries() {
  const list = document.querySelector('[data-offline-entries]');
  if (!list) return;
  const db = await openDb();
  const entries = await new Promise((resolve, reject) => {
    const request = db.transaction(RECORDS).objectStore(RECORDS).getAll();
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  closeDb(db);
  list.replaceChildren(...entries.sort((a, b) => b.opened_at - a.opened_at).map((entry) => {
    const item = document.createElement('li');
    const title = document.createElement('strong');
    const body = document.createElement('p');
    title.textContent = entry.title || 'Learning note';
    body.textContent = entry.body_markdown;
    item.append(title, body);
    return item;
  }));
}

function formPayload(form) {
  const data = new FormData(form);
  const operation = form.dataset.operation || form.dataset.offlineKind;
  const payload = {
    kind: operation,
    title: String(data.get('title') || '').slice(0, 200),
    body_markdown: String(data.get('body_markdown') || ''),
  };
  if (operation === 'create') payload.topic_id = Number(form.dataset.topicId);
  if (operation === 'edit') payload.entry_id = Number(form.dataset.entryId);
  return payload;
}

function init() {
  const root = document.documentElement;
  if (root.dataset.offlineEnabled !== 'true') return;
  const userKey = root.dataset.userKey || (location.pathname === '/offline/' ? localStorage.getItem(ACCOUNT_KEY) : '');
  if (!userKey) return;
  root.dataset.userKey = userKey;
  accountReady = clearPreviousAccount(userKey)
    .then(() => 'serviceWorker' in navigator ? navigator.serviceWorker.register('/sw.js', { scope: '/' }) : undefined)
    .catch(() => {});
  const status = document.querySelector('[data-offline-status]');
  const updateStatus = () => {
    if (status) {
      const offline = !navigator.onLine;
      status.dataset.state = offline ? 'offline' : 'online';
      const message = status.querySelector('[data-offline-message]');
      if (message) message.textContent = offline ? status.dataset.offlineLabel : '';
      status.hidden = !offline && !status.querySelector('[data-offline-queue-count]')?.textContent
        && status.querySelector('[data-install-app]')?.hidden !== false && status.dataset.conflicts !== 'true';
    }
  };
  window.addEventListener('online', () => {
    updateStatus();
    if (!document.querySelector('meta[name="csrf-token"]')?.content) {
      window.location.assign('/');
      return;
    }
    syncQueue().catch(() => {});
  });
  window.addEventListener('offline', updateStatus);
  window.addEventListener('offline-queue-changed', () => updateQueueCount().catch(() => {}));
  window.addEventListener('offline-sync-complete', (event) => {
    const message = document.querySelector('[data-offline-message]');
    const hasConflict = event.detail.results.some((result) => result.status === 'conflict_copy');
    const hasRejected = event.detail.results.some((result) => result.status === 'rejected');
    if (hasConflict && message) message.textContent = 'An offline edit conflicted with a newer version. Review the saved copy.';
    else if (hasRejected && message) message.textContent = 'Some offline changes need attention and remain saved on this device.';
    if (status && hasConflict) status.dataset.conflicts = 'true';
    if (status && (hasConflict || hasRejected)) status.hidden = false;
  });
  const installButton = document.querySelector('[data-install-app]');
  let installPrompt;
  window.addEventListener('beforeinstallprompt', (event) => {
    event.preventDefault();
    installPrompt = event;
    if (installButton) {
      installButton.hidden = false;
      if (status) status.hidden = false;
    }
  });
  installButton?.addEventListener('click', async () => {
    if (!installPrompt) return;
    await installPrompt.prompt();
    installPrompt = null;
    installButton.hidden = true;
  });
  updateStatus();

  if (root.dataset.dataLight === 'true') {
    document.querySelectorAll('link[rel="prefetch"], img[data-nonessential]').forEach((element) => element.remove());
  }
  document.querySelectorAll('[data-offline-entry]').forEach((node) => {
    try {
      const entry = JSON.parse(node.dataset.offlineEntry || 'null') || {
        id: Number(node.dataset.entryId), title: node.dataset.entryTitle,
        body_markdown: node.dataset.entryBody, version: Number(node.dataset.entryVersion),
      };
      saveSnapshot(entry, Number(root.dataset.offlineLimit) || 20);
    } catch { /* Invalid cache hint: keep page usable. */ }
  });
  document.querySelectorAll('[data-offline-form]').forEach((form) => form.addEventListener('submit', async (event) => {
    if (navigator.onLine) return;
    event.preventDefault();
    const statusNode = form.querySelector('[data-offline-save-status], [data-offline-form-status]')
      || form.parentElement?.querySelector('[data-offline-form-status]');
    try {
      await queueOperation(formPayload(form), form.dataset.baseVersion ? Number(form.dataset.baseVersion) : null);
      if (statusNode) {
        statusNode.textContent = form.dataset.queuedLabel || 'Saved on this device. Waiting to sync.';
        statusNode.hidden = false;
      }
    } catch {
      if (statusNode) {
        statusNode.textContent = form.dataset.queueErrorLabel || 'Could not save offline. Keep this page open and try again.';
        statusNode.hidden = false;
      }
    }
  }));
  document.querySelectorAll('[data-clear-drafts]').forEach((form) => form.addEventListener('submit', (event) => {
    if (form.dataset.offlineCleared === 'true') return;
    event.preventDefault();
    clearOfflineData().then(() => {
      form.dataset.offlineCleared = 'true';
      form.requestSubmit();
    }).catch(() => window.alert('Could not clear offline data. Please try logging out again.'));
  }));
  renderSavedEntries().catch(() => {});
  updateQueueCount().catch(() => {});
  syncQueue().catch(() => {});
}

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, { once: true });
else init();
