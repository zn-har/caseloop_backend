# CaseLoop Backend

FastAPI serves the product API. Routes are grouped into leads (advocate discovery and proposals), cases (matters, messages, documents and calendar), and operations (accounts, verification, administration and notifications). Python also runs the database migrations; Node runs the hearing-reminder worker.

## Local development

From this project, install dependencies and prepare a local PostgreSQL database.

```powershell
npm.cmd ci
uv sync --project apps --python 3.12 --locked
npm.cmd run db:up
npm.cmd run db:migrate
npm.cmd run dev:api
```

Configure Supabase Auth below, then start Next.js from the sibling frontend repository and sign in with a test account.

## Supabase Auth

Use a Supabase project in South Asia (Mumbai). In the backend `.env`, set
`CASELOOP_SUPABASE_URL`, `CASELOOP_SUPABASE_PUBLISHABLE_KEY`, and
`CASELOOP_SUPABASE_SECRET_KEY` from the project's dashboard. The secret key
belongs only in the backend environment. Restart FastAPI after changing these
settings.

Keep the Email provider enabled and turn off public sign-ups in Supabase.
Caseloop creates the Supabase identity server-side and continues to handle
email confirmation, password recovery links, emailed second factors, and
workspace sessions. Configure Caseloop's mail delivery for those flows. Use
test accounts until the residency of email delivery, logs, and backups has
been verified for production.

Supabase is the only login provider.
Keep the same Supabase project attached once accounts have been created.

### Google and Apple for clients

Create a separate Supabase project in South Asia (Mumbai) for client social
sign-in. Keep public signup and the Email provider settings in the password
project as described above. In the social project, enable signup, disable
Email and anonymous auth, and enable only the Google and Apple providers
you configure. Existing password accounts continue signing in with passwords.

Register `https://<social-project-ref>.supabase.co/auth/v1/callback` with the
identity provider. In the social project's Authentication URL Configuration,
allow `<CASELOOP_WEB_ORIGIN>/v1/auth/sso/callback` for each deployment origin.
Use the exact callback URL.

Set these in the backend environment and restart the API:

```dotenv
CASELOOP_SUPABASE_SOCIAL_URL=https://<social-project-ref>.supabase.co
CASELOOP_SUPABASE_SOCIAL_PUBLISHABLE_KEY=sb_publishable_...
CASELOOP_SUPABASE_SOCIAL_PROVIDERS=google,apple
```

List only providers configured in that project. Follow the
[Supabase Google setup](https://supabase.com/docs/guides/auth/social-sign-in/auth-google)
and [Supabase Apple setup](https://supabase.com/docs/guides/auth/social-sign-in/auth-apple).
Apple's web OAuth secret needs rotation every six months. Verify the identity
providers' processing locations before allowing real users to use these flows.

## Create an administrator

Sign-up offers only client and advocate accounts. Create administrators from the
server's shell, with `DATABASE_APP_URL` and the Supabase and mail settings in place:

```powershell
npm.cmd run auth:create-admin -- founder@example.com "Full Name"
```

The command shows the database and Supabase project it will use, then asks before
creating anything. It emails a link to choose a password, valid for 30 minutes.
Use "Forgot password" for a new link. Without mail settings, local development
prints the link instead. An email that already has an account is refused.

`DATABASE_APP_URL` is read from the environment only, not from `.env`.

## Run the whole backend in Docker

Docker runs the API, migrations, the hearing-reminder worker, PostgreSQL, Redis, S3Mock for documents and Mailpit for email.

```powershell
docker compose up -d --build
```

The API listens on `http://127.0.0.1:4000`. Start Next.js from the frontend repository as usual. Mailpit shows sent emails at `http://localhost:8025`. Use `docker compose logs -f api worker` to follow the API and worker, and `docker compose down` to stop everything. Run these from the backend root: Compose reads `CASELOOP_SUPABASE_*` from the `.env` file there.

To load the sample accounts and cases:

```powershell
docker compose run --rm -e CASELOOP_DEMO_MODE=1 seed
```

`npm.cmd run db:up` still starts only PostgreSQL and Redis, for running the API outside Docker.

The local containers relay `127.0.0.1:5432` to PostgreSQL (`infra/loopback-relay.sh`). Never set `CASELOOP_LOOPBACK_RELAY` in production.

## Checks and case permissions

Run `npm.cmd run typecheck` and `npm.cmd test`. The full suite requires migrated PostgreSQL. The browser suite also requires Chrome and frontend dependencies.

Request handling connects as the non-owner role `caseloop_app`. Product routes continue to use transaction-local PostgreSQL row-level security, with `case_members` governing case access. The owner role is reserved for migrations and fixtures.
