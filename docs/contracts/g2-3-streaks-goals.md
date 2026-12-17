# G2.3 streaks, milestones and goals contract

URLs:

| Name | Method | Path | Auth | Flag | Permission |
|---|---|---|---|---|---|
| `dashboard:dashboard` | GET | `/dashboard/` | login | `dashboard` | - |
| `analytics:goals` | GET, POST | `/analytics/goals/` | login | `goals` | - |
| `analytics:goal_toggle` | POST | `/analytics/goals/<goal_id>/toggle/` | login | `goals` | owner of goal |
| `analytics:goal_delete` | POST | `/analytics/goals/<goal_id>/delete/` | login | `goals` | owner of goal |
| `analytics:milestone_seen` | POST | `/analytics/milestones/<milestone_id>/seen/` | login | `streaks` | owner of milestone |

Context: `analytics/dashboard.html` and its HTMX fragment receive current streak, earned milestones, and active goal progress only when their respective flags are enabled. `analytics/goals.html` receives the validated form, active goal progress, paused goals, and configured per-user cap.

Forms: `GoalForm(metric, target, period)` accepts positive targets from 1 through 100000. Create rejects requests at `goals.max_per_user`; toggle and delete resolve only rows owned by the authenticated user. Validation is rendered inline.

Events: milestone dismissal is a CSRF protected POST. HTMX requests return 204 and emit `milestone-seen {id}`; the toast listener removes the acknowledged toast. Normal form submissions redirect back to the dashboard. Repeated dismissal is idempotent; a foreign identifier returns 404. Responses vary on `HX-Request`.

Audit: no separate audit event; the rows are the durable record of the user's goal changes and milestone acknowledgement.

Config: `analytics.streak_grace_hours` (6), `analytics.streak_rest_days_per_week` (1), `analytics.milestones` (`{"streak_days":[7,30,100],"total_minutes":[600,3000]}`), `goals.default_daily_minutes` (30), `goals.max_per_user` (10); flags `streaks` and `goals` default off.

Errors: disabled feature and foreign row identifiers return 404; invalid goal form returns 200 with field errors; unauthenticated requests redirect to login; unsupported methods return 405.

Perf: streak and goal calculations read the user's `DailyAggregate` rows and never scan `LearningEvent`. Milestone writes use a unique `(user, kind, value)` constraint and idempotent `get_or_create`.
