import { createAuth } from './auth.js';

export const localWebOrigin = process.env.CASELOOP_WEB_ORIGIN ?? 'http://localhost:3000';

export function createLocalAuth(provisionAdmin = false) {
  const secret = process.env.BETTER_AUTH_SECRET;
  if (!secret || secret.length < 32) {
    throw new Error('Set BETTER_AUTH_SECRET to a random value of at least 32 characters.');
  }

  return createAuth({
    baseURL: process.env.CASELOOP_PUBLIC_API_ORIGIN ?? localWebOrigin,
    webOrigin: localWebOrigin,
    secret,
    provisionAdmin,
    sendMail: async ({ purpose, url }) => {
      console.log(`[local auth] ${purpose}: ${url}`);
    },
  });
}
