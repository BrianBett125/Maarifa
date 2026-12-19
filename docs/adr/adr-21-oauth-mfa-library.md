# ADR-21: Use django-allauth for OAuth and MFA

- **Status:** Accepted, 2026-12-19
- **Decision owners:** Maarifa maintainers
- **Scope:** G5.4 account security

## Context

G5.4 needs Google and GitHub OAuth sign-in, TOTP MFA, recovery codes, connected-account management, and active-session controls. Maarifa has one shared sign-in flow and no tenant boundary before OAuth authentication. Provider credentials therefore need to be selected once per deployment, before any user or tenant can be known.

## Decision

Use the pinned `django-allauth` package for OAuth, MFA, and user-session flows. Keep provider client IDs and secrets in deployment environment variables. Enable OAuth and MFA through the existing feature flags. Restrict email-based account matching to verified Google and GitHub email claims, and require an explicit connect flow to match the signed-in user's email before linking. Require POST and CSRF for logout and session revocation.

## Consequences

- OAuth state and PKCE use the library's maintained OAuth 2 implementation.
- Provider credential rotation is a deployment operation shared by all users.
- Tenant-specific OAuth credentials are not supported unless Maarifa later introduces a tenant boundary before sign-in.
- MFA and session behavior follow allauth's authenticator and session models, with Maarifa middleware enforcing `mfa.required_roles`.
- The callback URLs are `/accounts/google/login/callback/` and `/accounts/github/login/callback/`.
