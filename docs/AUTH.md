# Authentication

Caseloop runs its own sign-in in FastAPI (`apps/caseloop_api/auth`). Accounts, password
hashes, sessions and sign-in codes live only in our PostgreSQL in India. No identity
vendor holds user data.

## What protects an account

| Threat | Defence |
|---|---|
| Stolen database | Argon2id password hashes; sessions, email links and sign-in codes stored as SHA-256 hashes |
| Password guessing | 5 wrong passwords lock the account for 15 minutes; 5 wrong sign-in codes lock the account for 15 minutes |
| Finding out who has an account | Sign-up, resend and forgot-password give the same answer for every email; unknown emails take as long as wrong passwords |
| Stolen password (advocates, admins) | 6-digit code emailed at every sign-in; single use, 10 minutes, at most one a minute. Weaker than an authenticator: whoever controls the inbox can also reset the password |
| Session theft / fixation | `__Host-` HttpOnly Secure SameSite=Lax cookie; a new token at every sign-in and after 2FA; staff sessions last 12 h, clients 14 days |
| CSRF | SameSite cookies, plus the API refuses writes whose `Origin` is not `CASELOOP_WEB_ORIGIN` |
| Someone registers your email first | Unconfirmed accounts cannot sign in; when the real owner proves the inbox through SSO, the squatter's password is deleted |
| SSO tricks | PKCE, `state` bound to the browser by cookie, nonce, signature/issuer/audience checks; Microsoft emails are never trusted to link accounts ("nOAuth") |

Consent to the terms and privacy notice is recorded per version in `consent_records` (DPDP Act).

## Authenticator apps (later version)

The first release uses emailed codes (`auth/email_code.py`). The authenticator logic
(`auth/two_factor.py`, the `two_factors` table) is kept but no endpoint calls it.
Turning it on needs setup and verify endpoints, the web screens, and a
`CASELOOP_TOTP_KEY` (Fernet key).

## Administrators

Administrators are created only with `npm run auth:create-admin` on the server; no
endpoint can create or promote one. Nobody sees a password: the new administrator
chooses it from a single-use emailed link. Each creation is audited as `admin_created`
with no actor, because it comes from the shell.

## Settings

Set as environment variables (or in `Caseloop_Backend/.env` locally).

| Variable | Needed | Notes |
|---|---|---|
| `CASELOOP_WEB_ORIGIN` | yes | The web app's origin, e.g. `https://caseloop.in` |
| `CASELOOP_SMTP_HOST`, `CASELOOP_SMTP_PORT`, `CASELOOP_SMTP_USER`, `CASELOOP_SMTP_PASSWORD`, `CASELOOP_MAIL_FROM` | production | Without them, development prints emails to the API console; production refuses to start sending |
| `CASELOOP_GOOGLE_CLIENT_ID`, `CASELOOP_GOOGLE_CLIENT_SECRET` | for Google SSO | The "Continue with Google" button appears only when set |
| `CASELOOP_MICROSOFT_TENANT_ID`, `CASELOOP_MICROSOFT_CLIENT_ID`, `CASELOOP_MICROSOFT_CLIENT_SECRET` | optional | One organisation's tenant (work/school accounts) |
| `CASELOOP_COOKIE_SECURE` | tests only | `false` only for the test client |

## Turning on Google sign-in

1. Google Cloud Console → APIs & Services → Credentials → Create OAuth client ID → Web application.
2. Authorised redirect URI: `<CASELOOP_WEB_ORIGIN>/v1/auth/sso/google/callback`
   (locally `http://localhost:3000/v1/auth/sso/google/callback`).
3. Put the client id and secret in the settings above and restart the API.

Google only confirms the person's identity during sign-in. We keep their Google subject id and email in our own database.

## Before launch

- **Required before any advocate or admin can sign in:** choose an email provider with India-region sending (e.g. AWS SES `ap-south-1` or Zoho ZeptoMail India) and set the SMTP variables.
- Add per-IP rate limiting in front of `/v1/auth/*` (Redis is already in the stack) to slow down spraying across many accounts.
