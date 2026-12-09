# CaseLoop Backend

FastAPI serves the product API. Routes are grouped into leads (advocate discovery and proposals), cases (matters, messages, documents and calendar), and operations (accounts, verification, administration and notifications). Node runs Drizzle migrations and the hearing-reminder worker.

## Local development

From this project, install dependencies and prepare a local PostgreSQL database.

```powershell
npm.cmd ci
uv sync --project apps --python 3.12 --locked
npm.cmd run db:up
npm.cmd run db:migrate -w apps/identity
$env:CASELOOP_DEMO_MODE = '1'
npm.cmd run db:seed -w apps/identity
npm.cmd run dev:api
```

Set `DEV=TRUE` in the backend root `.env` and restart the API to enable demo mode. Set `DEV=FALSE` to disable it. A shell value for `DEV` takes precedence.

The seed command replaces previous sample accounts and cases. Use a disposable local database. Start Next.js from the sibling frontend repository and choose **Client workspace** or **Advocate workspace** on the home page. Sample data is accessed as fixed fixture actors, without passwords or signup. Demo mode is opt-in and intended for local development while authentication is deferred.

## Checks and case permissions

Run `npm.cmd run typecheck` and `npm.cmd test`. The full suite requires migrated PostgreSQL. The browser suite also requires seeded demo workspaces, Chrome and frontend dependencies.

Request handling connects as the non-owner role `caseloop_app`. Product routes continue to use transaction-local PostgreSQL row-level security, with `case_members` governing case access. The owner role is reserved for migrations and fixtures.
