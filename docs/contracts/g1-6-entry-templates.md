# Contract: G1.6 Entry templates and focus-mode editor

## URLs

| Name | Method | Path | Auth | Flag | Permission |
|---|---|---|---|---|---|
| `new_entry` | GET/POST | `/new_entry/<topic_id>/` | login | `entry_templates` gates template selection only | existing owner-scoped entry flow |
| `template_picker` | GET | `/entries/templates/picker/` | login | `entry_templates` | none |
| `save_as_template` | POST | `/entries/<entry_id>/templates/save/` | login | `entry_templates` | `entry.edit` on the owned source entry |
| `template_edit` | GET/POST | `/entries/templates/<template_id>/edit/` | login | `entry_templates` | `entry.create`; the row must belong to the requester |
| `template_delete` | POST | `/entries/templates/<template_id>/delete/` | login | `entry_templates` | `entry.create`; the row must belong to the requester |

System templates are read-only in learner routes. Operators edit them through Django admin. A row with `is_system=True` has no owner; a user row has an owner and `is_system=False`.

## Context

- `new_entry.html` receives `selected_template` when a permitted `?template=<id>` is selected, `templates_enabled`, and the existing topic/form/tag/editor/draft context.
- `edit_entry.html` receives the existing entry context plus `templates_enabled` for the save-as-template action.
- `_template_picker.html` receives `templates`: visible templates with `preview_html` rendered by `core.config.render_markdown`; only sanitized output is marked safe.
- `template_edit.html` receives an owner-scoped template and `EntryTemplateForm`.

## Fragments

- `_template_picker.html` is returned by GET `template_picker` for HTMX and by the full `template_picker.html` page otherwise. New-entry pages link to it normally and enhance the same link with HTMX; choosing a card navigates to `new_entry?template=<id>`, so it works without JavaScript.

## Forms

- `EntryTemplateForm`: `name`, `description`, `body_markdown`. The server trims and bounds the name/description, checks the existing Markdown render limit, and verifies the source renders through the sanitizer. Invalid form values render inline; the client never decides validity.
- `save_as_template`: creates a user-owned template from the owned entry's title/body (the body is the entry's original Markdown source); user may choose the name and description.
- `template_edit`: updates only an owner-scoped user template. System rows and other users' rows return 404.
- `template_delete`: POST only; deletes only an owner-scoped user template.

## Events and audit

- No `HX-Trigger` events; mutations use ordinary POST and redirect.
- No audit record: these are user-owned content operations, not configuration, authentication, or workflow changes.

## Config

- `entry_templates` feature flag, seeded off.
- `templates.max_per_user`, global integer setting, default 50; invalid stored values fall back to 50.
- Template bodies are validated through the existing renderer and sanitizer. Entry saves continue through `EntryForm`/`Entry.save` and optimistic locking.

## Errors

- 404 for a disabled template route, unknown template, another user's template/entry/topic, or attempts to edit/delete a system template through learner routes.
- 403 for an authenticated owner without the required `entry.edit` or `entry.create` grant.
- 422 for invalid template or entry bodies, including `editor.max_chars` overflow; inline field errors are shown.
- At the per-user cap, save-as-template re-renders the source entry with a clear form error; existing templates remain editable/deletable.

## Performance

- Picker: at most 4 cold database queries (topic, flag, cap setting, template rows); templates ordered by system status, name, and id, bounded by the per-user cap plus six system rows. Config cache hits reduce this further.
- No unbounded entry or topic queries; the editor keeps its existing preview debounce and autosave cadence.
