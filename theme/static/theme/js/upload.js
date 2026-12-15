function csrf() {
  return document.querySelector('meta[name="csrf-token"]')?.content || '';
}

function post(url, data) {
  return fetch(url, { method: 'POST', body: data, headers: { 'X-CSRFToken': csrf() }, credentials: 'same-origin' });
}

function put(url, file, contentType, progress) {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open('PUT', url);
    request.setRequestHeader('Content-Type', contentType);
    request.upload.onprogress = (event) => {
      if (event.lengthComputable) progress(Math.round(event.loaded * 100 / event.total));
    };
    request.onload = () => request.status >= 200 && request.status < 300 ? resolve() : reject(new Error('Upload failed.'));
    request.onerror = () => reject(new Error('Network error.'));
    request.send(file);
  });
}

export function init(root = document) {
  root.querySelectorAll('.mf-attachment-upload[data-presign]').forEach((form) => {
    if (form.dataset.uploadReady) return;
    form.dataset.uploadReady = 'true';
    const input = form.querySelector('input[type=file]');
    input?.addEventListener('dragover', (event) => { event.preventDefault(); });
    input?.addEventListener('drop', (event) => {
      event.preventDefault();
      const file = event.dataTransfer?.files?.[0];
      if (!file) return;
      const transfer = new DataTransfer();
      transfer.items.add(file);
      input.files = transfer.files;
    });
    form.addEventListener('submit', async (event) => {
      const file = form.querySelector('input[type=file]')?.files?.[0];
      if (!file) return;
      event.preventDefault();
      const status = form.querySelector('[data-upload-status]');
      const data = new FormData();
      data.set('name', file.name);
      data.set('content_type', file.type || 'application/octet-stream');
      data.set('size', String(file.size));
      data.set('alt_text', form.querySelector('[name=alt_text]')?.value || '');
      try {
        status.textContent = 'Preparing upload…';
        const response = await post(form.dataset.presign, data);
        if (response.status === 503) { form.submit(); return; }
        const presigned = await response.json();
        if (!response.ok) throw new Error(presigned.error || 'Could not start upload.');
        let uploaded = false;
        for (let attempt = 0; attempt < 3 && !uploaded; attempt += 1) {
          try {
            status.textContent = 'Uploading: 0%';
            await put(presigned.url, file, presigned.content_type,
              (percent) => { status.textContent = `Uploading: ${percent}%`; });
            uploaded = true;
          } catch (error) {
            if (attempt === 2) throw error;
            status.textContent = `Upload failed. Retrying (${attempt + 1}/2)…`;
          }
        }
        const confirmed = await post(presigned.confirm_url, new FormData());
        if (!confirmed.ok) throw new Error((await confirmed.json()).error || 'Could not confirm upload.');
        status.textContent = 'Scanning…';
        const poll = async () => {
          const result = await fetch(presigned.status_url, { credentials: 'same-origin' });
          const item = await result.json();
          if (item.status === 'pending') return window.setTimeout(poll, 1500);
          status.textContent = item.status === 'ready'
            ? (item.reused ? 'Ready. Existing file reused.' : 'Ready.')
            : `Upload ${item.status}: ${item.reason}`;
          if (item.status === 'ready') document.body.dispatchEvent(new CustomEvent('attachment-ready', { detail: item }));
          if (item.status === 'rejected' || item.status === 'quarantined') {
            document.body.dispatchEvent(new CustomEvent('attachment-rejected', { detail: { reason: item.reason } }));
          }
          if (item.status === 'ready') window.location.reload();
        };
        poll();
      } catch (error) {
        status.textContent = error.message;
      }
    });
  });
}
