# G2.4 notification contract

The Django application owns consent, verified-address state, reminder eligibility,
templates, and the durable daily delivery claim. It renders a message before
calling the independent sender process. The sender imports only the standard
library and never imports Django, models, or the application database.

## Send API

`POST /v1/send` accepts a bearer token and JSON matching
[`send.schema.json`](../../contracts/notifications/v1/send.schema.json):

```json
{
  "idempotency_key": "42:2026-12-17:goal.reminder",
  "recipient": "learner@example.test",
  "subject": "Your study goal",
  "text": "A few minutes today.",
  "html": "<p>A few minutes today.</p>"
}
```

The response matches `send.response.schema.json`. `GET /health/` is a liveness
probe. Authentication, payload size, exact keys, field lengths, and recipient
syntax are checked before contacting Postmark.

The sender retries an explicit HTTP 429 twice with bounded backoff. It does not
retry a timeout or a server error because the provider may have accepted that
message and does not support idempotency keys. The application database's
unique `(user, local_date, kind)` delivery row prevents the scheduler and
duplicate task execution from claiming the same reminder twice. An ambiguous
transport result is recorded as failed for operator inspection and is not
automatically retried.

## Learner routes

- `POST /notifications/preferences/` saves email opt-in, reminder time, and
  quiet hours. A new or changed address remains ineligible until verified.
- `GET /notifications/verify/<signed-token>/` displays confirmation;
  `POST` confirms it. Links expire after three days.
- `GET /notifications/unsubscribe/<signed-token>/` displays confirmation;
  `POST` immediately disables the email channel without a login.
- `POST /notifications/webhooks/postmark/bounce/` accepts Basic-authenticated
  Postmark bounce events. Hard/inactive bounces mark the address and disable
  the channel; duplicate events are safe.

Reminder eligibility uses the learner's current timezone and local date. The
sweep runs every 15 minutes, checks a 15-minute target window, requires an
active unmet goal and verified opted-in address, and excludes quiet hours.
Changing stored preferences affects the next sweep without deployment.

## Evaluation

Gate coverage includes schema-to-fixture agreement, signed link state changes,
verified-only eligibility, quiet-hour boundaries, DST local-date behavior,
delivery claim idempotency, and mocked provider outcomes. The marked eval
contains a golden DST-boundary expectation and runs with `pytest -m eval`.
