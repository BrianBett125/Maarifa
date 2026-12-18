# G3.5 Retention and revision reminder contract

## Analytics routes

- `GET /analytics/retention/?scope=all` returns the retention SVG fragment and its accessible data table. `scope` may be `all`, `deck`, or `topic`; deck and topic scopes require an owner-scoped `scope_id`. Unknown scopes return 400; missing or foreign scoped objects return 404.
- `GET /analytics/retention/weak-topics/` returns the weakest-topic fragment for the authenticated owner.
- Both endpoints require login and the `flashcards` feature flag. The dashboard embeds the same chart and weak-topic fragment when flashcards are enabled.

Retention points are local-day snapshots derived from non-undone `ReviewLog` rows whose `state_before` is `review`. Good and Easy grades count as successes. A date with no observations is represented as missing data, never as zero retention. Rebuilds are deterministic and replace the owner's prior snapshot set.

## Review routes

- `GET /flashcards/review/?topic=<id>` scopes the due queue and review-start page to an owned topic; omitting `topic` uses the full queue.
- `POST /flashcards/review/start/` accepts optional `topic_id` and creates or resumes the review session.

## Reminder delivery

The `notifications.reminder_sweep` schedule runs `notifications.tasks.sweep_due_reviews`. The sweep checks the user's local day and configured reminder time, quiet hours, verified current email address, email opt-in, absence of a review today, and `reminders.min_due`. It creates one `revision.reminder` delivery claim per user and local date. Delivery rechecks eligibility and uses the existing signed unsubscribe flow and provider idempotency key.

## Configuration and scheduled work

- `retention.window_days`: global integer setting, default 30, bounded to 1–365.
- `reminders.min_due`: global integer setting, default 10, bounded to 1–5000 at evaluation.
- `analytics.retention_compute`: enabled nightly schedule for `analytics.tasks.compute_retention`.
- `analytics/management/commands/rebuild_retention`: deterministic manual rebuild command.
