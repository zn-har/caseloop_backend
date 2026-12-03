import { APIError, betterAuth, type BetterAuthOptions, type DBAdapter } from 'better-auth';
import { drizzleAdapter } from 'better-auth/adapters/drizzle';
import { eq } from 'drizzle-orm';
import { AsyncLocalStorage } from 'node:async_hooks';

import { withService, type Tx } from './db/client.js';
import { accounts, consentRecords, sessions, users, verifications } from './db/schema.js';

export const signupConsent = new AsyncLocalStorage<boolean>();
export const policyVersion = '2026-11-30';

type AuthMail = {
  purpose: 'verify email' | 'reset password';
  email: string;
  url: string;
};

function authDatabase(options: BetterAuthOptions): DBAdapter {
  const adapterFor = (tx: Tx): DBAdapter => {
    const adapter = drizzleAdapter(tx, {
      provider: 'pg',
      schema: { user: users, account: accounts, session: sessions, verification: verifications },
    })(options);
    return {
      ...adapter,
      async create<T extends Record<string, unknown>, R = T>(query: {
        model: string; data: Omit<T, 'id'>; select?: string[]; forceAllowId?: boolean;
      }) {
        const created = await adapter.create<T, R>(query);
        if (query.model === 'user' && signupConsent.getStore()) {
          if (!created || typeof created !== 'object' || !('id' in created) || typeof created.id !== 'string') {
            throw new Error('The new user ID is required to record signup consent.');
          }
          await tx.insert(consentRecords).values({
            userId: created.id, tosVersion: policyVersion, privacyVersion: policyVersion,
          });
        }
        return created;
      },
    };
  };

  // Credential lookup starts before a user is known. Only this identity adapter
  // uses service context. Case queries use the resolved user's RLS context.
  return {
    id: 'caseloop-drizzle',
    create: (query) => withService((tx) => adapterFor(tx).create(query)),
    findOne: (query) => withService((tx) => adapterFor(tx).findOne(query)),
    findMany: (query) => withService((tx) => adapterFor(tx).findMany(query)),
    count: (query) => withService((tx) => adapterFor(tx).count(query)),
    update: (query) => withService((tx) => adapterFor(tx).update(query)),
    updateMany: (query) => withService((tx) => adapterFor(tx).updateMany(query)),
    delete: (query) => withService((tx) => adapterFor(tx).delete(query)),
    deleteMany: (query) => withService((tx) => adapterFor(tx).deleteMany(query)),
    consumeOne: (query) => withService((tx) => adapterFor(tx).consumeOne(query)),
    incrementOne: (query) => withService((tx) => adapterFor(tx).incrementOne(query)),
    transaction: (run) => withService((tx) => run(adapterFor(tx))),
  };
}

export function createAuth(config: {
  baseURL: string;
  webOrigin: string;
  secret: string;
  sendMail: (mail: AuthMail) => Promise<void>;
  provisionAdmin?: boolean;
}) {
  return betterAuth({
    appName: 'CaseLoop',
    baseURL: config.baseURL,
    basePath: '/v1/auth',
    secret: config.secret,
    trustedOrigins: [config.webOrigin],
    telemetry: { enabled: false },
    database: authDatabase,
    advanced: { database: { generateId: 'uuid' } },
    account: {
      fields: { providerId: 'provider', accountId: 'providerAccountId', password: 'passwordHash' },
    },
    user: {
      fields: { image: 'avatar' },
      additionalFields: {
        role: {
          type: 'string',
          defaultValue: 'client',
          transform: {
            input(value) {
              if (value === 'admin' && config.provisionAdmin) return value;
              if (value !== 'client' && value !== 'lawyer') {
                throw APIError.fromStatus('BAD_REQUEST', { message: 'Choose a client or lawyer account.' });
              }
              return value;
            },
          },
        },
      },
    },
    verification: { fields: { value: 'token' } },
    emailAndPassword: {
      enabled: true,
      minPasswordLength: 12,
      requireEmailVerification: true,
      revokeSessionsOnPasswordReset: true,
      sendResetPassword: ({ user, url }) =>
        config.sendMail({ purpose: 'reset password', email: user.email, url }),
    },
    emailVerification: {
      sendOnSignUp: true,
      sendVerificationEmail: ({ user, url }) =>
        config.sendMail({ purpose: 'verify email', email: user.email, url }),
    },
    databaseHooks: {
      user: {
        create: {
          before: async (user) => config.provisionAdmin ? { data: { ...user, role: 'admin' } } : undefined,
        },
      },
      session: {
        create: {
          before: async (session) => {
            const [user] = await withService((tx) =>
              tx.select({ isActive: users.isActive })
                .from(users)
                .where(eq(users.id, session.userId)),
            );
            if (!user?.isActive) {
              throw APIError.fromStatus('FORBIDDEN', { message: 'This account cannot sign in.' });
            }
          },
        },
      },
    },
  });
}
