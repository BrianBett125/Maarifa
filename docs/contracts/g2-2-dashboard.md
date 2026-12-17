# G2.2 dashboard contract

```text
Route:    dashboard   | GET | /dashboard/?period=7|30|90 | login | dashboard flag
Response: full analytics/dashboard.html, or analytics/fragments/_dashboard_stats.html
Target:   #dashboard-stats; Vary: HX-Request
Service:  analytics.dashboard.dashboard_data(user, period='30', now=None)
Inputs:   aggregate-only study totals; owner-scoped live entries/topics; the entry workflow
Flags:    dashboard, progress_charts (both seeded off)
```

The view refreshes today's local-day rollup through G2.1 before rendering. The
dashboard data service reads at most 53 weeks of `DailyAggregate` rows in one
bounded query. Time totals never scan the event log; a single indexed latest-open
lookup supplies the continue card. Today/week/month and selected-period values
use the user's configured local calendar dates. Entry progress is
the mean ordered workflow-state position, scaled to 0–100; an entry without a
state is treated as the workflow initial state. Topics with no entries are not
included in the top-five progress list.

When `progress_charts` is off, the period stats, activity table, continue card,
and recent entries remain available without chart graphics. The heatmap includes
SVG title/description and per-day tooltips; its daily table is a native `<details>`
fallback. All dashboard records are scoped to the signed-in user.
