import nodemailer from 'nodemailer';

export function configuredMail() {
  const host = process.env.CASELOOP_SMTP_HOST;
  const from = process.env.CASELOOP_MAIL_FROM;
  if (!host || !from) throw new Error('Set CASELOOP_SMTP_HOST and CASELOOP_MAIL_FROM for email delivery.');
  const port = Number(process.env.CASELOOP_SMTP_PORT ?? 465);
  const transport = nodemailer.createTransport({
    host, port, secure: port === 465, requireTLS: port !== 465,
    connectionTimeout: 6000, socketTimeout: 12000,
    auth: process.env.CASELOOP_SMTP_USER ? {
      user: process.env.CASELOOP_SMTP_USER, pass: process.env.CASELOOP_SMTP_PASSWORD,
    } : undefined,
  });
  return async (to:string, subject:string, text:string) => {
    await transport.sendMail({from,to,subject,text});
  };
}
