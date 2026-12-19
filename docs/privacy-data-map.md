# Privacy data map

This page maps current product behavior to the rights described by the Kenya
Data Protection Act, 2019. It is an engineering inventory, not a privacy notice
or legal opinion. The public privacy policy and terms remain omitted until the
owner supplies the text required by plan item OD-7.

The Office of the Data Protection Commissioner summarizes rights to be
informed, access, object, correction, and deletion on its [data subject rights
page](https://odpc.go.ke/rights-of-a-data-subject/index.html). The Act also
describes data portability and retention in sections 38–40 in the [official
ODPC-hosted Act](https://odpc.go.ke/wp-content/uploads/2024/02/TheDataProtectionAct__No24of2019.pdf).

| Right or principle | Product behavior | Current limit |
| --- | --- | --- |
| Be informed (section 26) | Settings → Privacy and data shows live counts by account data category. This document maps the data behavior and controls. | A complete public privacy notice still needs owner-provided text (OD-7). |
| Access (section 26) | G5.2 exports provide a downloadable copy in JSON, Markdown, or PDF when the `exports` flag is enabled. | Export formats and size limits are operator-configured. |
| Object to processing (sections 26 and 36) | Settings lets a learner stop learning-activity tracking; AI consent can be withdrawn; study reminders can be disabled. | Account and security processing needed to operate sign-in remains active while the account exists. |
| Rectification (sections 26 and 40) | Learners can edit their topics, notes, profile email, and preferences in the app. | Not every authentication identifier is directly editable; support processes need owner-provided policy text. |
| Erasure and retention (sections 26, 39, and 40) | Re-authenticated account deletion enters a configurable grace period, then removes live account rows and files. Learning events and aggregates are deleted through the analytics privacy service; old audit records are anonymized. | Encrypted backups can retain deleted data until `backups.retain_days` expires (30 days by default). Storage cleanup retries on schedule. |
| Data portability (section 38) | G5.2 JSON exports are machine-readable and include owned learning records. | Direct controller-to-controller transfer is not implemented. |
| Data minimization and purpose limitation (section 25) | Learning activity events contain event kinds and durations, not note text or search terms. AI prompts are not persisted; usage audits store counts, model, and timing. | Operators must still configure infrastructure providers and retention appropriately. |

## Data categories

The live inventory is derived from Django's actual user relationships plus the
polymorphic user-scoped `Setting` rows and file objects attached to owned
content and portability jobs. It includes:

- Account identifiers, login methods, authenticator and recovery state,
  sessions, role assignments, and API tokens.
- Topics, notes, revisions, attachments, tags, links, collections, bookmarks,
  learning paths, schedules, cards, reviews, quizzes, and search documents.
- Learning events, daily aggregates, study sessions, goals, retention metrics,
  milestones, and reports.
- AI consent, embeddings, recommendations, learning objectives, and request
  usage metadata. Prompts and learner text are not stored in the usage audit.
- Notification addresses and delivery history, import previews, and export
  jobs and files.

## Cookies

The app uses the Django session cookie for sign-in, the CSRF cookie for
cross-site request protection, and the language preference cookie for public
visitors. The learning activity beacon is controlled by a user setting and does
not use a tracking cookie. There is no advertising or third-party analytics
cookie configured in the application.

## Encrypted backups

Nightly PostgreSQL and private media snapshots are encrypted with AES-256-GCM
using `BACKUP_ENCRYPTION_KEYS`. The first key encrypts new archives; later keys
allow restores of archives made before rotation. Keep retired keys until all
archives encrypted by them have expired. The object storage adapter requests
S3 server-side encryption as a second layer. Local development writes backups
under the ignored `private_backups/` directory.
