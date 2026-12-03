// Local-only sample data: test clients, advocates and cases in every stage.
//
// Accounts are created through Better Auth (real password hashes, consent
// records). Case activity runs through withRls() as the acting user, so the
// same RLS policies and triggers as the API decide membership and status.
// Re-running deletes the previous seed accounts (@caseloop.test) first.

import { randomBytes, randomUUID } from 'node:crypto';
import { and, eq, inArray, like, sql } from 'drizzle-orm';

import { signupConsent } from './auth.js';
import { closePools, withOwner, withRls, type AppUser, type Tx } from './db/client.js';
import * as t from './db/schema.js';
import { createLocalAuth, localWebOrigin } from './local-auth.js';

const seedDomain = '@caseloop.test';
const seedPassword = 'caseloop-test-2026';

type SeedAccount = { key: string; name: string; role: 'client' | 'lawyer' };

const seedAccounts: SeedAccount[] = [
  { key: 'client', name: 'Asha Menon', role: 'client' },
  { key: 'client2', name: 'Rohan Iyer', role: 'client' },
  { key: 'lawyer', name: 'Adv. Priya Sharma', role: 'lawyer' },
  { key: 'lawyer2', name: 'Adv. Kabir Khan', role: 'lawyer' },
  { key: 'lawyer3', name: 'Adv. Neha Rao', role: 'lawyer' },
];

const advocateProfiles = {
  lawyer: {
    barRegistration: 'MAH/1234/2014', barCouncil: 'Bar Council of Maharashtra and Goa',
    specialisations: ['Property Law', 'Civil Law'], experience: 11, languages: ['English', 'Hindi', 'Marathi'],
    cities: ['Mumbai'], qualifications: ['LL.B.', 'LL.M.'], verificationStatus: 'verified' as const,
    bio: 'Tenancy, lease and property title disputes in Mumbai courts.',
  },
  lawyer2: {
    barRegistration: 'DEL/5678/2017', barCouncil: 'Bar Council of Delhi',
    specialisations: ['Family Law', 'Property Law'], experience: 7, languages: ['English', 'Hindi', 'Urdu'],
    cities: ['Delhi', 'Mumbai'], qualifications: ['LL.B.'], verificationStatus: 'verified' as const,
    bio: 'Family settlements and property partition matters.',
  },
  lawyer3: {
    barRegistration: 'KAR/9012/2021', barCouncil: 'Karnataka State Bar Council',
    specialisations: ['Corporate & Commercial'], experience: 3, languages: ['English', 'Kannada'],
    cities: ['Bengaluru'], qualifications: ['B.A. LL.B.'], verificationStatus: 'pending' as const,
    bio: 'Startup contracts and commercial agreements.',
  },
};

function emailFor(key: string) {
  return `${key}${seedDomain}`;
}

function guardLocalOnly() {
  if (process.env.NODE_ENV === 'production' || process.env.CASELOOP_LOCAL_AUTH !== '1') {
    throw new Error('Set CASELOOP_LOCAL_AUTH=1 outside production to seed local sample data.');
  }
  // Only password hashing runs here; no cookie or link signed with it is used.
  process.env.BETTER_AUTH_SECRET ??= randomBytes(32).toString('hex');
}

// Seed bookkeeping and the admin/email stand-ins below are not actions any app
// role performs, so they use the owner connection rather than RLS.
async function removePreviousSeed() {
  await withOwner(async (tx) => {
    const previous = await tx.select({ id: t.users.id }).from(t.users).where(like(t.users.email, `%${seedDomain}`));
    const ids = previous.map((user) => user.id);
    if (!ids.length) return;
    await tx.delete(t.auditLogs).where(inArray(t.auditLogs.actorUserId, ids));
    await tx.delete(t.events).where(inArray(t.events.userId, ids));
    await tx.delete(t.cases).where(inArray(t.cases.clientId, ids));
    await tx.delete(t.users).where(inArray(t.users.id, ids));
  });
}

async function createAccounts(): Promise<Record<string, AppUser>> {
  const auth = createLocalAuth();
  const people: Record<string, AppUser> = {};
  for (const account of seedAccounts) {
    const { user } = await signupConsent.run(true, () => auth.api.signUpEmail({
      body: {
        email: emailFor(account.key), name: account.name, password: seedPassword, role: account.role,
        callbackURL: new URL('/?verified=1', localWebOrigin).toString(),
      },
    }));
    // Stands in for opening the verification link. Better Auth returns a
    // placeholder user for an existing email, so confirm the row is real.
    const verified = await withOwner((tx) => tx.update(t.users).set({ emailVerified: true })
      .where(and(eq(t.users.id, user.id), eq(t.users.email, emailFor(account.key)))).returning({ id: t.users.id }));
    if (!verified.length) throw new Error(`Could not create ${emailFor(account.key)}.`);
    people[account.key] = { id: user.id, role: account.role };
  }
  return people;
}

async function addAdvocateProfiles(people: Record<string, AppUser>) {
  // Stands in for the lawyer submitting proof and an admin reviewing it.
  await withOwner(async (tx) => {
    for (const [key, profile] of Object.entries(advocateProfiles)) {
      const reviewed = profile.verificationStatus === 'verified';
      await tx.insert(t.lawyerProfiles).values({
        userId: people[key].id, ...profile, submittedAt: new Date(),
        reviewedAt: reviewed ? new Date() : null,
        verificationNote: reviewed ? 'Seed data: registration accepted.' : null,
      });
    }
  });
}

type Matter = {
  title: string; category: string; city: string; assistanceType: string;
  urgency: 'low' | 'medium' | 'high' | 'critical'; description: string;
};

async function postMatter(client: AppUser, matter: Matter): Promise<string> {
  return withRls(client, async (tx) => {
    const { rows } = await tx.execute<{ n: string }>(sql`SELECT nextval('app.case_reference_number') AS n`);
    const refId = `CL-${new Date().getUTCFullYear()}-${String(rows[0].n).padStart(4, '0')}`;
    // ID chosen up front like the API: RETURNING would be checked against the
    // read policy before the trigger has added the client's membership.
    const caseId = randomUUID();
    await tx.insert(t.cases).values({ ...matter, id: caseId, refId, status: 'open', clientId: client.id });
    await recordActivity(tx, caseId, client.id, 'job_posted', 'Matter posted');
    return caseId;
  });
}

async function recordActivity(tx: Tx, caseId: string, actorId: string, action: string, title: string) {
  await tx.insert(t.timelineEvents).values({ caseId, category: action, title, actorUserId: actorId });
  await tx.insert(t.events).values({ caseId, userId: actorId, name: action });
  await tx.insert(t.auditLogs).values({ entityId: caseId, entityType: 'case', actorUserId: actorId, action });
}

async function sendProposal(lawyer: AppUser, caseId: string, scope: string, feesRupees: number, timeline: string,
  feeSchedule: { label: string; amount: string }[] = []): Promise<string> {
  const proposalId = randomUUID();
  await withRls(lawyer, (tx) => tx.insert(t.proposals).values({
    id: proposalId, caseId, lawyerId: lawyer.id, scope, feesPaise: feesRupees * 100, timeline, feeSchedule,
  }));
  return proposalId;
}

async function acceptProposal(client: AppUser, caseId: string, proposalId: string) {
  await withRls(client, async (tx) => {
    await tx.update(t.proposals).set({ status: 'accepted' }).where(eq(t.proposals.id, proposalId));
    await tx.execute(sql`UPDATE proposals SET status='declined' WHERE case_id=${caseId} AND status='submitted'`);
    await recordActivity(tx, caseId, client.id, 'proposal_accepted', 'Proposal accepted');
  });
}

async function sendMessage(sender: AppUser, caseId: string, body: string, minutesAgo: number) {
  // Envelope storage per ARCHITECTURE-MVP §4 — never a plaintext column.
  const envelope = { version: 1, algorithm: 'plain', payload: Buffer.from(body).toString('base64') };
  const createdAt = new Date(Date.now() - minutesAgo * 60_000);
  await withRls(sender, (tx) => tx.insert(t.messages).values({ id: randomUUID(), caseId, senderId: sender.id, envelope, createdAt }));
}

async function schedule(author: AppUser, caseId: string, kind: 'hearing' | 'deadline' | 'task', title: string,
  daysFromNow: number, assignedTo?: string, completed = false) {
  const dueAt = new Date(Date.now() + daysFromNow * 86_400_000);
  dueAt.setUTCHours(5, 0, 0, 0); // 10:30 IST
  await withRls(author, async (tx) => {
    await tx.insert(t.calendarEntries).values({
      id: randomUUID(), caseId, kind, title, dueAt, assignedTo, completed, createdBy: author.id,
    });
    await recordActivity(tx, caseId, author.id, 'calendar_added', `${kind[0].toUpperCase()}${kind.slice(1)} scheduled`);
  });
}

async function seedCases(people: Record<string, AppUser>) {
  const { client, client2, lawyer, lawyer2 } = people;

  // Engaged matter: the full workspace (messages, calendar, proposal history).
  const lease = await postMatter(client, {
    title: 'Commercial lease renewal review', category: 'Property Law', city: 'Mumbai',
    assistanceType: 'Contract Review', urgency: 'medium',
    description: 'My shop lease in Andheri ends next month. The landlord sent renewal terms with a 30% rent increase and a new lock-in clause. Opposing party: landlord, Mr. D. Kapoor.',
  });
  const accepted = await sendProposal(lawyer, lease, 'Review the renewal deed, flag unfair clauses and draft a counter-proposal letter.',
    15000, 'One week', [{ label: 'On engagement', amount: '7500.00' }, { label: 'On final letter', amount: '7500.00' }]);
  await sendProposal(lawyer2, lease, 'Review the lease and attend one negotiation meeting.', 22000, 'Two weeks');
  await acceptProposal(client, lease, accepted);
  await sendMessage(client, lease, 'Hello, I have uploaded nothing yet — should I send the old lease too?', 180);
  await sendMessage(lawyer, lease, 'Yes please, the 2021 lease and the landlord\'s letter. I will compare the clauses.', 150);
  await sendMessage(client, lease, 'Will do this evening. The landlord wants an answer by Friday.', 30);
  await schedule(lawyer, lease, 'task', 'Upload previous lease and landlord letter', 1, client.id);
  await schedule(lawyer, lease, 'hearing', 'Negotiation meeting with landlord', 1);
  await schedule(lawyer, lease, 'deadline', 'Reply to landlord renewal notice', 4);
  await schedule(lawyer, lease, 'task', 'Draft counter-proposal letter', 3, lawyer.id);
  await schedule(client, lease, 'task', 'Share shop rent receipts', -1, client.id, true);

  // Two proposals waiting for the client's decision.
  const tenancy = await postMatter(client, {
    title: 'Tenant refusing to vacate flat', category: 'Property Law', city: 'Mumbai',
    assistanceType: 'Court Representation', urgency: 'high',
    description: 'My tenant in Powai stopped paying rent four months ago and will not vacate after notice. Opposing party: tenant, Mr. S. Verma.',
  });
  await sendProposal(lawyer, tenancy, 'Send legal notice and file an eviction suit before the Small Causes Court.', 45000, 'Three to six months',
    [{ label: 'Legal notice', amount: '10000.00' }, { label: 'On filing', amount: '35000.00' }]);
  await sendProposal(lawyer2, tenancy, 'Legal notice and representation through first hearing.', 38000, 'Four months');

  // Freshly posted, no proposals yet — visible to verified advocates under Open matters.
  await postMatter(client, {
    title: 'Consumer complaint against builder', category: 'Civil Law', city: 'Mumbai',
    assistanceType: 'Legal Consultation', urgency: 'low',
    description: 'Possession of my flat is delayed by two years. I want advice on filing before the consumer commission or MahaRERA.',
  });

  // Another client's matter — Asha must never see it.
  await postMatter(client2, {
    title: 'Mutual consent divorce', category: 'Family Law', city: 'Delhi',
    assistanceType: 'Court Representation', urgency: 'medium',
    description: 'We have agreed on terms and need help with the joint petition and the cooling-off period.',
  });
}

async function seedLocalData() {
  guardLocalOnly();
  await removePreviousSeed();
  const people = await createAccounts();
  await addAdvocateProfiles(people);
  await seedCases(people);
  console.log(`Seeded local sample data. Password for every account: ${seedPassword}`);
  for (const account of seedAccounts) console.log(`  ${account.role.padEnd(6)} ${emailFor(account.key).padEnd(22)} ${account.name}`);
}

try {
  await seedLocalData();
} catch (error) {
  console.error(error instanceof Error ? error.message : 'Seeding failed.');
  if (error instanceof Error && error.cause) console.error(error.cause);
  process.exitCode = 1;
} finally {
  await closePools();
}
