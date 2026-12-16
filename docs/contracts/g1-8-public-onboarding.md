# G1.8 public site and onboarding contract

## Frozen review rubric

Reference: `plan.md` §4.2 and §G1.8. The project style guide is the source of truth
for visual language; the existing public routes, feature flags, templates, topic
and entry models are the source of truth for product claims and behavior.

The release passes when:

- A first-time visitor can identify the product, its learning workflow, and the
  registration action from the home page without scrolling past the hero.
- The public home contains the forest-green two-column hero, CSS-only product
  illustration, live feature tiles, three steps, real workflow deep-dives, CTA
  band, and a column footer. Every link resolves to a public route or a real
  section; legal links stay absent until approved text exists.
- The home has exactly one `h1`, passes axe in light and dark themes, and has no
  horizontal overflow at 320, 375, 768, 1280, and 1440 CSS pixels.
- A new learner can register and create their first note with one sample-topic
  action. The action creates exactly one marked topic and two entries copied
  from a system template; repeating or racing the action creates no duplicate.
- Onboarding state is derived from live topics, entries, tag assignments, and
  successful search requests. Search telemetry contains no query text. Dismissal
  is a boolean `Setting` scoped to the current user.
- `robots.txt`, `sitemap.xml`, OpenGraph/Twitter metadata, and scalable SVG
  favicon variants resolve and describe only public, real pages.

## Measurable outcome

The first-note browser flow must finish in under 120 seconds, measured from the
registration form's first interaction through the first saved sample entry.
The deterministic gate also asserts one topic and two entries after the first
sample request and the same counts after a repeated request. Onboarding tests
assert each checklist item changes only when its corresponding real activity
exists.

## Privacy and scope

Search completion records only the authenticated actor and event name. Search
terms and result content are never copied to the audit stream. Privacy and terms
routes are excluded until owner-provided text is available.
