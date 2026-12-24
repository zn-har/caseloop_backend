# CaseLoop — working agreement

## Commits

- **Never add `Co-Authored-By` or any co-author trailer.** The founder is the
  only author. Plain, descriptive messages; no tool attribution.

## Code style — human-oriented

Write for the next person reading the file at 1 a.m. during an incident:

- Names should say what a thing *is* or *does* in the product's language
  (`caseMembers`, `verificationNote`, `acceptedProposal` — not `data`, `item`,
  `svc`).
- Small functions with one reason to change. If a function needs a section
  comment to explain itself, split it.
- Comments explain **why** (a constraint, a legal rule, a deliberate
  trade-off), not what the next line does. Link to the doc section when it
  helps (`§4`).
- Prefer explicit, boring code over clever abstractions. No premature
  generic layers; duplication is cheaper than the wrong abstraction in a
  one-person codebase.
- Keep the domain boundary honest: `packages/core` stays I/O-free; the API
  owns rules; the web app renders and mirrors rules for UX only.
- Tests describe behaviour in plain language (`client CANNOT upload into
  another case`), not implementation details.

## Deployment constraint (do not forget)

Cost-efficient **and** India-resident. Decision and costs:
`docs/DEPLOYMENT.md`. Summary: OCI Mumbai (home region) with the Ampere A1
Always Free VM upgraded to Pay As You Go, running the Compose stack; OCI
Object Storage or S3 `ap-south-1` for documents + backups. Target ~$0–3/month.
Fallback if OCI signup/capacity blocks: one 2 GB India VPS, ~$16–24/month.
Railway, Fly, Render, and Neon (no Mumbai) cannot meet the residency rule.
Upgrade only on measured triggers, not anticipation.

## Repository map

```
apps   Python 3.12 + FastAPI. Owns product endpoints, authorization, and OpenAPI.
  caseloop_api/main.py           FastAPI entry point and application setup.
  caseloop_api/routes/v1/router.py  Registers product endpoints under /v1.
  caseloop_api/routes/v1/endpoints/ Product routers by feature.
  caseloop_api/schemas/         Pydantic request and response models by feature.
  caseloop_api/auth/            Local demo actor lookup and permission checks.
  caseloop_api/db/              Connection pool, Alembic migrations, and RLS policies (policies.sql).
  caseloop_api/integrations/    Object storage client.
  caseloop_api/scripts/         Operator commands, such as creating an administrator.
  caseloop_api/core/            Timeline helpers and shared vocabularies.
apps/identity  Node 24. Reminder jobs and local seed data.
  src/db/         Database access and table types for the Node code.
  src/mail/       Email delivery.
  src/reminders/  Hearing reminders and their worker.
  src/scripts/    Local seed data.
packages/core  Domain types, zod schemas, state machines, vocabularies. No I/O.
docs/      DEPLOYMENT.md (hosting decision).
docker-compose.yml  Whole local backend: API, worker, Postgres 17, Redis 7 (+ MinIO under 'storage' profile).
infra/     Dockerfiles and local container data.
```

## Commands

```bash
npm run db:up                         # Postgres + Redis
(cd apps && uv run alembic revision --rev-id 0002 -m "what changes")  # new migration; write its SQL by hand
npm run db:migrate                    # tables + RLS policies (idempotent)
npm run db:seed     -w apps/identity  # local sample accounts + cases (CASELOOP_DEMO_MODE=1)
npm run auth:create-admin -- EMAIL "NAME"  # administrator; emails a password link
npm run dev:api                       # :4000, GET /healthz
npm test                              # Node and Python suites; requires migrated PostgreSQL
npm run typecheck                     # TypeScript workspaces
```

Security rule that is not negotiable: request handling connects as
`caseloop_app` through `with_rls()` (Python) or `withRls()` (identity);
`case_members` is the single authorization
source; the leakage suite must stay green.
