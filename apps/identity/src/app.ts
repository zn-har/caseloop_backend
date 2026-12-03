import { Hono } from 'hono';

import { policyVersion, signupConsent, type createAuth } from './auth.js';

export function createApp(auth?: ReturnType<typeof createAuth>) {
  const app = new Hono();

  app.use('/v1/*', async (c, next) => {
    c.header('Cache-Control', 'no-store');
    c.header('Referrer-Policy', 'no-referrer');
    await next();
  });

  if (auth) {
    app.post('/v1/auth/sign-up/email', async (c) => {
      const body = await c.req.raw.clone().json().catch(() => null);
      if (!body || typeof body !== 'object' || !('consent' in body) || body.consent !== true
        || !('policyVersion' in body) || body.policyVersion !== policyVersion) {
        return c.json({ message: 'Accept the current terms and privacy policy to create an account.' }, 400);
      }
      return signupConsent.run(true, () => auth.handler(c.req.raw));
    });
    app.on('POST', [
      '/v1/auth/sign-in/email',
      '/v1/auth/sign-out',
      '/v1/auth/revoke-sessions',
      '/v1/auth/request-password-reset',
      '/v1/auth/reset-password',
    ],(c) => auth.handler(c.req.raw));
    app.on('GET', ['/v1/auth/verify-email', '/v1/auth/reset-password/:token', '/v1/auth/get-session'], (c) =>
      auth.handler(c.req.raw),
    );
  } else {
    app.all('/v1/auth/*', (c) => c.json({ error: 'auth_unavailable' }, 503));
  }

  app.notFound((c) => c.json({ error: 'not_found' }, 404));
  return app;
}
