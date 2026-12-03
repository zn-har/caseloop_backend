import { serve } from '@hono/node-server';

import { createApp } from './app.js';
import { createLocalAuth } from './local-auth.js';
import { createAuth } from './auth.js';
import { configuredMail } from './mail.js';

const port = Number(process.env.CASELOOP_IDENTITY_PORT ?? 4001);
const localAuth = process.env.NODE_ENV !== 'production' && process.env.CASELOOP_LOCAL_AUTH === '1';

function smtpIdentity() {
  const webOrigin = process.env.CASELOOP_WEB_ORIGIN;
  const secret = process.env.BETTER_AUTH_SECRET;
  if (!webOrigin?.startsWith('https://') || !secret || secret.length < 32) {
    throw new Error('Configure an HTTPS web origin and a strong Better Auth secret.');
  }
  const send = configuredMail();
  return createAuth({baseURL:process.env.CASELOOP_PUBLIC_API_ORIGIN ?? webOrigin, webOrigin, secret,
    sendMail: ({purpose,email,url}) => send(email, purpose === 'verify email' ? 'Verify your CaseLoop email' : 'Reset your CaseLoop password',
      'Use this link to '+purpose+' for your CaseLoop account.\n\n'+url),
  });
}
const app = createApp(localAuth ? createLocalAuth() : process.env.CASELOOP_SMTP_HOST ? smtpIdentity() : undefined);

serve({ fetch: app.fetch, port, hostname: '127.0.0.1' }, (info) => {
  console.log(`caseloop-identity listening on http://127.0.0.1:${info.port}`);
});
