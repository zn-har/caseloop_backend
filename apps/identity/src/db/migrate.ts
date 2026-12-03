// Migration runner.
//   1. Bootstrap the non-owner app role `caseloop_app` + grants (idempotent).
//   2. Apply drizzle DDL migrations (journal-tracked).
//   3. Apply RLS policies (idempotent SQL).
//
// Run: npm run db:migrate -w apps/identity after npm run db:up.
// Generate DDL after a schema change with npm run db:generate -w apps/identity.

import { migrate } from 'drizzle-orm/node-postgres/migrator';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { drizzle } from 'drizzle-orm/node-postgres';
import pg from 'pg';

import * as schema from './schema.js';

const OWNER_URL =
  process.env.DATABASE_URL ?? 'postgres://caseloop:caseloop@localhost:5432/caseloop';

const here = path.dirname(fileURLToPath(import.meta.url));
const migrationsFolder = path.resolve(here, '../../drizzle');
const policiesPath = path.resolve(here, 'policies.sql');

async function main() {
  const pool = new pg.Pool({ connectionString: OWNER_URL });

  // ── 1. App role + grants ──────────────────────────────────────────────────
  // The application role is NOT the table owner: RLS applies to it. The owner
  // (migrations role) bypasses RLS and must never serve requests.
  await pool.query(`
    DO $bootstrap$
    BEGIN
      IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'caseloop_app') THEN
        CREATE ROLE caseloop_app LOGIN PASSWORD 'caseloop_app';
      END IF;
    END
    $bootstrap$;
  `);

  await pool.query(`
    GRANT USAGE ON SCHEMA public TO caseloop_app;
    GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO caseloop_app;
    GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO caseloop_app;
    ALTER DEFAULT PRIVILEGES IN SCHEMA public
      GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO caseloop_app;
    ALTER DEFAULT PRIVILEGES IN SCHEMA public
      GRANT USAGE, SELECT ON SEQUENCES TO caseloop_app;
  `);

  // ── 2. Drizzle DDL ────────────────────────────────────────────────────────
  const db = drizzle(pool, { schema });
  await migrate(db, { migrationsFolder });
  console.log('drizzle migrations applied');

  // ── 3. RLS policies ───────────────────────────────────────────────────────
  const policies = readFileSync(policiesPath, 'utf8');
  await pool.query(policies);
  console.log('RLS policies applied');

  // The policies create the app schema on a fresh database.
  await pool.query(`
    GRANT USAGE ON SCHEMA app TO caseloop_app;
    GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO caseloop_app;
    GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO caseloop_app;
    GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA app TO caseloop_app;
  `);

  await pool.end();
}

main().catch((err) => {
  console.error('migrate failed:', err);
  process.exit(1);
});
