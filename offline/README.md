# Offline and PWA

Run migrations before enabling the `pwa` and `offline_mode` feature flags. Both flags are seeded off. With both flags enabled, the root-scoped worker caches a generic offline shell and same-origin static resources; it does not cache authenticated pages or note content. The browser stores recent opened entry snapshots and pending operations in an IndexedDB database named for the authenticated user id. Logout and account changes clear the old account database and app caches.

The root endpoints are `GET /manifest.webmanifest`, `GET /sw.js`, `GET /offline/`, and `POST /sync/`. The client sends `{device_id, operations:[{client_op_id,base_version,payload}]}` with batches of up to ten operations. Each payload uses `kind=create|edit`; edit payloads include `entry_id`, title and body. Results are per operation: `applied`, `conflict_copy`, or `rejected`. A stale edit creates a new entry with a dated conflict suffix; it never updates the server version. Replaying an operation id returns the recorded result. The Settings link lets learners compare the original with conflict copies and merge by hand.

`pwa.cache_version` versions static caches. `pwa.offline_entries` controls the number of recent notes retained on device (default 20). `ui.data_light` is a user preference that suppresses optional prefetching. No API token is stored in browser storage.

The install prompt appears when the browser exposes the install event. The offline status banner reports queued changes. Data-light mode skips nonessential thumbnails and prefetches while retaining opened note snapshots. `pwa.cache_version` changes the worker's static cache namespace; `pwa.offline_entries` defaults to 20. No API token is stored in browser storage.

Conflict corpus: `evals/offline/g53_conflicts.json`. Regression tests are in `offline/tests/test_sync.py`; browser acceptance is defined in `theme/tests/test_offline_browser.py` and uses the repository browser marker.
