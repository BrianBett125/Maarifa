# ADR-17: Transactional email provider for G2.4

- Date: 2026-12-17
- Status: Accepted for adapter implementation; provider account activation remains an operator deployment step.

## Decision

Use Postmark's transactional REST API behind `services/notifications` for the first production adapter. The web application sends only rendered payloads to that service. Keep the service boundary provider-neutral so the adapter can change without making the web app or its ORM aware of a vendor.

## Options

| Provider | Cost at current published rates | Transport and bounce handling | East Africa fit |
|---|---|---|---|
| **Postmark** | Free developer tier covers 100 messages/month; Basic includes 10,000/month for $15, with $1.80 per extra 1,000. | REST API and SMTP; typed bounce webhook reports hard/soft outcomes. The webhook is not signed, so use HTTP Basic Auth, restrict ingress where possible, and deduplicate events. | No public regional inbox-placement benchmark was found. Postmark is the lower-operations first option; verify with a real pilot to common Kenyan and regional mailbox providers. |
| **Amazon SES** | Essentials is $0.16 per 1,000 for new accounts under the current pricing; à-la-carte pricing lists $0.10 per 1,000. Pro adds a $105 monthly account/region fee. | REST API and regional SMTP; bounce feedback uses SNS or event publishing. New accounts start sandboxed, limited to verified recipients and 200 messages/day until production access is approved. | AWS lists an Africa (Cape Town) region, but that alone does not establish inbox placement in East Africa. Sending and identity setup are region-specific. |

Postmark's current price and SMTP/API capabilities are published on its [pricing page](https://postmarkapp.com/pricing) and [email API guide](https://postmarkapp.com/developer/api/email-api). Its [bounce webhook documentation](https://postmarkapp.com/developer/webhooks/bounce-webhook) describes hard-bounce suppression and the need to secure and deduplicate webhook events. AWS publishes current SES [pricing](https://aws.amazon.com/ses/pricing/), [sandbox limits](https://docs.aws.amazon.com/ses/latest/dg/request-production-access.html), and [region-specific identity/feedback requirements](https://docs.aws.amazon.com/ses/latest/dg/regions.html).

## Why

At small initial volume, SES has the lower per-message cost, but account sandbox exit, region-specific setup, and SNS/event plumbing add operational work. Postmark provides one transactional API plus structured bounce events and has a low-risk 100-message trial tier. Because public sources do not establish comparative placement for Kenyan inboxes, the choice is based on operational fit; a real low-volume pilot must measure verification and reminder delivery before production rollout.

The app and sender service use environment variables for endpoints and credentials. This ADR does not create a provider account, authorize paid usage, or put credentials in the repository.

## Consequences

- The service uses the Postmark REST API and requires `POSTMARK_SERVER_TOKEN` and a verified `NOTIFICATIONS_FROM_EMAIL` in production.
- Postmark does not currently provide API idempotency keys. The web-app delivery ledger claims each `(user, local_date, kind)` exactly once and does not retry ambiguous outcomes; the service retries only explicit rate-limit rejections. A transient network failure can therefore lose a reminder rather than risk sending it twice.
- `POSTMARK_WEBHOOK_USERNAME` and `POSTMARK_WEBHOOK_PASSWORD` protect bounce callbacks; the handler must not log full bounce content.
- SMTP remains an option for a later adapter. No provider SDK dependency is needed for the initial adapter.
- Track hard-bounce, verification, and send outcomes during a small East Africa pilot; revisit this ADR if delivery quality or price is poor.
