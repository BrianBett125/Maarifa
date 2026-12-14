# Maarifa Frontend Redesign

## Purpose and decision

This plan applies the premium enterprise visual direction requested in the
master redesign brief while retaining Maarifa's forest-green identity. The
user's latest steering chooses forest green over the earlier blue proposal.
`frontend.md` remains the identity reference. The implementation remains a
Django template application using
its existing Bootstrap 5.3.8 layer, custom CSS tokens/components, and vanilla
JavaScript islands. No backend, route, schema, auth, permission, validation, or
API contract changes are in scope.

The design references are [Vodafone Business](https://www.vodafone.com/business),
[Stripe Dashboard](https://support.stripe.com/topics/dashboard),
[Linear](https://linear.app/), [Vercel](https://vercel.com/), and
[Ramp](https://ramp.com/). The goal is their disciplined hierarchy, useful
navigation, information density, and restrained interaction design. No logos,
brand assets, proprietary styles, or red palette are reused.

## Repository and product assessment

### Architecture

- Django 5.2 renders HTML from `learning_logs`, `accounts`, and `theme` apps.
- Bootstrap 5.3.8 is vendored under `theme/static/theme/vendor/` and imported
  into the lowest CSS cascade layer by `theme/static/theme/css/bootstrap.css`.
- Shared visual styles are already separated into `tokens.css`, `base.css`,
  `components.css`, and `utilities.css`; self-hosted Inter and Lucide SVG are
  already present. Vanilla ES modules provide navigation, toast, confirmation,
  and Markdown preview interactions. There is no Node build or client router.
- Templates inherit `learning_logs/base.html` → `theme/base.html`. Shared
  includes cover navigation, messages, footer, page header, card, empty state,
  icons, status badges, and destructive confirmation.
- The application has no public REST/GraphQL API or websocket layer. Existing
  forms submit to Django views with CSRF; Markdown preview is the only JSON
  interaction. The database and authorization rules remain authoritative.

### Screens and workflows found

| Surface | Existing real capability | Redesign treatment |
| --- | --- | --- |
| Public home `/` | Product introduction, register/login calls to action | Forest-green editorial landing composition; retain real copy and routes |
| Topics `/topics/` | Owner-scoped topics, state/count/activity, sorting, pagination, empty state | Workspace landing; retain server-side sort/page and responsive table/cards |
| Topic detail | Entry list, lifecycle badges/transitions, attachments | Clear topic context, reading-first entry cards, existing actions and policies |
| Topic create/edit/delete | Django validation and POST confirmation | Consistent form and destructive-action surfaces |
| Entry create/edit/delete | Markdown editing, live sanitized preview, POST confirmation | Authoring-focused layout; retain editor contract and server validation |
| Attachment add/remove/download | Feature-gated upload and owner-scoped file responses | Responsive upload/list states; keep policy hints and confirmation |
| Login/register/password flows | Django auth forms, `next`, errors and redirects | Focused authentication composition, preserving fields and error summary |
| 400/403/404/500 | Custom themed responses | Apply shared type, surface, and navigation tokens |
| Django admin/styleguide | Existing operator and component surfaces | Keep Bootstrap/admin behavior; ensure palette tokens and component samples stay coherent |

The app has no supported business KPI, chart data source, notifications,
organization menu, or separate profile/settings route. The redesign will not
create fake metrics or nonfunctional controls. A small navigation rail is
appropriate only for authenticated learner screens, where Home and Topics are
real destinations; guests retain a compact public/auth navigation.

### Visual and engineering gaps

- The shared palette is forest green, sage, and teal; token values need to stay aligned with this established identity.
- The public hero is a narrow centered panel with substantial unused desktop
  space; authenticated pages share a plain horizontal masthead with little
  workspace context.
- Topics already has useful server-rendered sorting, pagination, state, and
  mobile cards. These capabilities should be refined, not duplicated with
  client-side behavior.
- Entry cards, forms, confirmation screens, and authentication share the same
  component primitives but could use more deliberate page widths, headers, and
  navigation context.
- `components.css` currently combines common components, shell, and domain
  surfaces. Preserve its token/component conventions and keep new shell rules
  scoped and brief; do not add a second framework or a large visual-effects
  layer.
- Existing strengths to preserve include the Bootstrap cascade-layer wrapper,
  Inter and Lucide self-hosting, contrast gate, reduced-motion handling,
  keyboard skip link, accessible labels/error summaries, CSRF, owner checks,
  safe Markdown preview, attachment policy, and visual baselines.

## Design direction

Build a calm, high-trust learning workspace: white and cool-neutral surfaces,
deep slate text, restrained forest-green and teal emphasis, crisp dividers,
compact navigation, comfortable reading widths, and visible focus/feedback
states. Use forest green for brand actions and teal for interaction emphasis
while retaining distinct semantic lifecycle
colors (draft, in progress, reviewing, mastered).

The authenticated shell uses a fixed-width desktop navigation rail with only
real destinations, a compact context header, a scrollable content region, and a
responsive mobile drawer with backdrop and Escape handling. Public and auth
screens use a slimmer top navigation. No global search, alert center, profile
menu, or charts are shown until a real route/data source exists.

## Forest-green design tokens

CSS custom properties in `theme/static/theme/css/tokens.css` remain the single
source of truth. Existing approved forest, sage, and teal values remain the
brand foundation and are verified by the repository's contrast gate.

| Token family | Light direction | Dark direction | Use |
| --- | --- | --- | --- |
| Brand | `#1B2E27` | `#C5D7AD` | Primary actions, selected navigation, key brand surfaces |
| Brand hover | `#16261F` | `#D6E2C6` | Hovered primary actions |
| Accent/link | `#0E7490` | `#5EEAD4` | Links, focus, selected controls |
| Accent soft | `#E6F2F4` | `#12283A` | Selected rows, info callouts |
| Text | `#0F172A` | `#E6EBF3` | Headings and primary copy |
| Secondary text | `#5B6664` | `#9AA7BD` | Supporting copy and metadata |
| Canvas | `#F7F8F7` | `#0B1220` | App background |
| Surface | `#FFFFFF` | `#121A2B` | Cards, tables, menus |
| Sunken surface | `#F1F3F2` | `#0E1526` | Inputs, secondary panels |
| Borders | `#E2E6E5` / strong `#7F8986` | `#27324A` / strong `#64748B` | Dividers and control boundaries |
| Semantic | Existing accessible green/amber/red/status mapping | Existing dark semantic mapping | Success, warning, danger, lifecycle |

Typography keeps self-hosted Inter and the current scale. Spacing, radius,
elevation, z-index, and motion remain on the `--mf-*` scale. Shell widths,
content widths, tap targets, focus rings, and reduced-motion behavior are
expressed through tokens or named component rules, not scattered values.

## Component and page architecture

- **Shell:** `theme/base.html` owns skip link, authenticated/public shell
  composition, messages, main landmark, footer, and scripts. The nav component
  renders links only when routes exist. `nav.js` owns drawer open/close, focus
  return, backdrop, and Escape behavior; the server-rendered links remain usable
  without JavaScript.
- **Primitives:** existing `.mf-btn`, `.mf-field`, `.mf-alert`, `.mf-badge`,
  `.mf-card`, `.mf-table`, `.mf-modal`, `.mf-toast`, `.mf-empty`, and
  `.mf-page-header` remain the shared API. Domain templates continue composing
  these classes.
- **Learner surfaces:** home, topic list/detail, topic and entry forms,
  attachment controls, and confirmations use purposeful widths and information
  hierarchy while preserving all template form names, actions, IDs, and routes.
- **Auth and errors:** keep Django form fields, validation, redirects, and error
  summaries; use a focused auth layout and consistent error-card treatment.
- **Data:** only display existing topic count, entry count, workflow status,
  activity timestamps, entry Markdown, and attachment policy/results. Do not
  introduce client-side sorting, fake graph data, or duplicated validation.
- **Dependencies:** none planned. Existing Bootstrap, Inter, Lucide sprite,
  Django, and Playwright/axe tooling cover the requirements.

## Implementation phases

1. **Audit and plan:** map actual apps, routes, templates, styles, interactions,
   current references, and existing test lanes. This document records findings.
2. **Forest identity:** retain the approved light/dark forest, sage, and teal
   palette, use the hero token for brand surfaces, and keep contrast checks as
   the final authority.
3. **Workspace shell:** add authenticated rail and context header; preserve a
   compact guest header; implement keyboard-safe responsive drawer and current
   route states.
4. **Page composition:** refine public hero, topics workspace, topic detail,
   authoring/forms, auth, confirmation, and error page rhythm using existing
   primitives and supported data only.
5. **Interaction and responsive finish:** verify drawer, Bootstrap collapse
   behavior where retained, toast focus, editor, 320/375/768/1280 widths,
   reduced motion, and touch targets.
6. **Verification and review:** run contrast/budget gates, template lint,
   relevant Django/browser lanes, full suite for the shared-shell change,
   visual comparisons, keyboard/axe review, and inspect changed screenshots.

## Verification strategy and acceptance

- Existing URLs, methods, form fields, POST/CSRF behavior, `next` redirects,
  owner scoping, permission decisions, validation, Markdown sanitization,
  upload limits, download names, sort/page query handling, and workflow
  transitions remain unchanged.
- Contrast gate passes for light and dark modes. Keyboard focus remains visible;
  drawer supports Escape/backdrop and returns focus; no controls are decorative.
- Existing Playwright accessibility, responsive, and visual lanes pass at their
  current viewports. Refreshed baseline images are manually reviewed.
- `ruff`, `djlint`, asset budget, migration check, and full pytest/coverage lane
  pass. Browser console has no new errors.
- Responsive inspection covers 320, 375, 768, 1280, and 1440 CSS pixel widths.
- No backend/schema/API changes, fabricated data, new dependencies, or broken
  route behaviors are accepted.

## Current task status

Assessment, implementation, and verification are complete on
`frontend-forest-green-redesign`. The shared forest-green system is preserved;
the authenticated workspace shell, public landing composition, responsive
navigation, and built-in password screens have been refined. The existing
topics, entries, attachments, validation, permissions, and Django route
contracts remain the source of truth.

The change introduces no frontend dependencies and no backend or schema
changes. Django admin retains its framework-owned interface. The product has
no chartable business metrics or alert/profile routes, so these are not added.

Verification recorded for this implementation: `manage.py check` clean; Ruff
and djlint clean; all 44 light/dark contrast pairs pass; CSS is 55,300/61,440
bytes and JS 10,014/20,480 bytes; 12 responsive browser tests and 42 browser
accessibility tests pass; visual baseline tests pass; the full suite reports
1,091 passed and 95.46% coverage. Refreshed snapshots cover the six public and
learner surfaces. The drawer interaction now exercises 375, 768, and 991 pixel
viewports. No package build exists because this server-rendered project has no
frontend build pipeline.
