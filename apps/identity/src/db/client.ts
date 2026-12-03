// DB access layer. Two roles, two pools:
//   owner   — migrations, bootstrap, test fixtures. Bypasses RLS by ownership.
//   app     — the only role request handling may use. RLS applies.
//
// Every request-scoped unit of work goes through withRls(), which opens a
// transaction and sets the session variables the policies read (§4):
//   SET LOCAL app.user_id / app.user_role
// `service` is the elevated server context, only settable from server code.

import { drizzle } from 'drizzle-orm/node-postgres';
import { type NodePgDatabase } from 'drizzle-orm/node-postgres';
import pg from 'pg';

import * as schema from './schema.js';

const OWNER_URL =
  process.env.DATABASE_URL ?? 'postgres://caseloop:caseloop@localhost:5432/caseloop';
const APP_URL =
  process.env.DATABASE_APP_URL ??
  'postgres://caseloop_app:caseloop_app@localhost:5432/caseloop';

export type AppRole = 'client' | 'lawyer' | 'admin' | 'service';
export type AppUser = { id: string; role: AppRole };

export const ownerPool = new pg.Pool({ connectionString: OWNER_URL, max: 5 });
export const appPool = new pg.Pool({ connectionString: APP_URL, max: 10 });

export type Tx = NodePgDatabase<typeof schema>;

/** Owner-privilege work: migrations, bootstrap, test seeding. Never request paths. */
export async function withOwner<T>(fn: (tx: Tx) => Promise<T>): Promise<T> {
  const client = await ownerPool.connect();
  try {
    const db = drizzle(client, { schema });
    await client.query('BEGIN');
    try {
      const result = await fn(db);
      await client.query('COMMIT');
      return result;
    } catch (err) {
      await client.query('ROLLBACK').catch(() => {});
      throw err;
    }
  } finally {
    client.release();
  }
}

/** App-role work under RLS. This is how all request handling touches the DB. */
export async function withRls<T>(user: AppUser, fn: (tx: Tx) => Promise<T>): Promise<T> {
  const client = await appPool.connect();
  try {
    await client.query('BEGIN');
    // SET LOCAL semantics via set_config(..., is_local := true) — scoped to
    // this transaction, cannot leak to the pool.
    await client.query('SELECT set_config($1, $2, true)', ['app.user_id', user.id]);
    await client.query('SELECT set_config($1, $2, true)', ['app.user_role', user.role]);
    const db = drizzle(client, { schema });
    try {
      const result = await fn(db);
      await client.query('COMMIT');
      return result;
    } catch (err) {
      await client.query('ROLLBACK').catch(() => {});
      throw err;
    }
  } finally {
    client.release();
  }
}

/** Elevated server context (RLS: admin-equivalent). Signup, membership grants,
 *  reminder fan-out, deletion cascades. Never expose to request payloads. */
export async function withService<T>(fn: (tx: Tx) => Promise<T>): Promise<T> {
  return withRls({ id: '00000000-0000-0000-0000-000000000000', role: 'service' }, fn);
}

export async function closePools(): Promise<void> {
  await Promise.all([ownerPool.end(), appPool.end()]);
}
