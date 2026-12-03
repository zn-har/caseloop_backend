# CaseLoop Backend

FastAPI lives in `apps/api`, Better Auth and migrations in `apps/identity`, and domain code in `packages/core`. The sibling `Caseloop` project runs the Next.js web app.

## Local development

Install Node.js 24, Python 3.12, uv, and Docker. Run these commands from this project.

```powershell
npm.cmd ci
uv sync --project apps/api --python 3.12 --locked
npm.cmd run db:up
npm.cmd run db:migrate -w apps/identity
```

For data created before the split, set `$env:CASELOOP_DATA_DIR = 'C:/work/Caseloop/infra/data'` before starting Compose.

Start identity in one terminal.

```powershell
$env:CASELOOP_LOCAL_AUTH = '1'
$env:BETTER_AUTH_SECRET = node -e "console.log(require('node:crypto').randomBytes(32).toString('hex'))"
npm.cmd run dev:identity
```

In another terminal, run `npm.cmd run dev:api`. Check [API health](http://127.0.0.1:4000/healthz). Then start the frontend from the sibling `Caseloop` project.

Run `npm.cmd run typecheck` and `npm.cmd test` with the migrated development database running. The browser suite also needs Chrome and the frontend dependencies installed. Set `CASELOOP_WEB_ROOT` if the frontend lives outside the sibling `Caseloop` folder.

```powershell
uv run --project apps/api --group browser --locked pytest apps/api/browser
```

See the [India hosting decision](docs/DEPLOYMENT.md) for deployment.

## Security model (do not bypass)

- The app connects as the **non-owner role** `caseloop_app`; RLS applies to it.
  The owner role (`caseloop`) is for migrations/fixtures only — never request paths.
- The FastAPI case route uses `with_rls()` to set `app.user_id` and `app.user_role` for the transaction. The internal identity service uses its `withRls()` helper for credential lookup.
- `case_members` is the single authorization source for case access.
- The leakage suite (`apps/identity/test/rls.leakage.test.ts`) must
  stay green: an unrelated authenticated user gets **zero rows** from every
  case-scoped table.
- The API uses the elevated `service` context for identity lookups and credential writes. Case-list requests use the verified client’s ID and the PostgreSQL case policies.
