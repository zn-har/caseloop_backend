import { randomBytes } from 'node:crypto';
import { and, eq } from 'drizzle-orm';

import { closePools, withService } from './db/client.js';
import { users } from './db/schema.js';
import { createLocalAuth, localWebOrigin } from './local-auth.js';

async function provisionAdmin() {
  if (process.env.NODE_ENV === 'production' || process.env.CASELOOP_LOCAL_AUTH !== '1') {
    throw new Error('Enable local authentication before provisioning a local administrator.');
  }
  const email = process.argv[2]?.trim().toLowerCase();
  const name = process.argv[3]?.trim();
  if (!email || !name) throw new Error('Usage: npm run auth:create-admin -w apps/identity -- EMAIL NAME');

  const existingUser = await withService((tx) => tx.select({ id: users.id }).from(users)
    .where(eq(users.email, email)).limit(1));
  if (existingUser.length) throw new Error('That email already belongs to a CaseLoop account.');

  const auth = createLocalAuth(true);
  const password = randomBytes(24).toString('base64url');
  const { user } = await auth.api.signUpEmail({
    body: { email, name, password, callbackURL: new URL('/?verified=1', localWebOrigin).toString() },
  });
  const createdAdmin = await withService((tx) => tx.select({ id: users.id }).from(users)
    .where(and(eq(users.id, user.id), eq(users.email, email), eq(users.role, 'admin'))).limit(1));
  if (!createdAdmin.length) throw new Error('Administrator creation could not be confirmed.');
  console.log(`[local auth] initial admin password: ${password}`);
}

try {
  await provisionAdmin();
} catch (error) {
  console.error(error instanceof Error ? error.message : 'Administrator creation failed.');
  process.exitCode = 1;
} finally {
  await closePools();
}
