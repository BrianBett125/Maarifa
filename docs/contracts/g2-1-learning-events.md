# G2.1 learning events and daily aggregates contract

## Contract: G2.1 Learning events and daily aggregates

```text
URLs:     beacon     | POST | /analytics/beacon/       | login | - | entry.view
          set_tracking| POST | /analytics/tracking/     | login | - | -
Context:  settings.html -> analytics_enabled: bool
Fragments:none; settings submits as a normal form and redirects
Forms:    tracking preference POST -> enabled=true|false; invalid values return 422
          beacon POST -> kind, entry_id, duration_s (study.time only), event_id (UUID)
Events:   entry.opened on first visible entry card; entry.created/edited after a
          successful write; search.run after a qualifying search; study.time from
          visible, active entry intervals. No query, title, body, or snippet is stored.
Audit:    preference writes use the Setting audit path; privacy detachment records
          only the count of detached references, not content or event payloads
Config:   analytics.enabled (user, default true);
          analytics.min_session_seconds (global, default 30);
          analytics.max_event_seconds (global, default 1800);
          analytics.rollup ScheduleConfig (nightly)
Errors:   204 for accepted, duplicate, short, or disabled events; 400 for invalid
          payload; 404 for an entry outside the user's live scope; 429 above the
          per-user beacon rate limit. Preference POST redirects on success.
Perf:     beacon <= 7 DB queries; rollup groups by user and local date
```

## Data and privacy rules

- `LearningEvent` is append-only through normal model and queryset writes.
  Only `analytics.privacy` may detach content references or remove a user's
  events as part of an explicit privacy operation.
- Trashing an entry or topic detaches references immediately. Restoring content
  does not reattach historical events. Event and aggregate counts remain.
- Event metadata is empty for browser events. Client input never supplies
  metadata, owner ids, timestamps, or event kinds outside the allowlist.
- Beacon UUIDs are unique per user, so retries do not double-count.
- Day grouping always uses the learner's current `ui.timezone`; UTC timestamps
  remain the stored source of truth.
- The scheduled rollup and `rebuild_aggregates` command share one aggregation
  function. Rebuilding is idempotent and includes late-arriving events.
