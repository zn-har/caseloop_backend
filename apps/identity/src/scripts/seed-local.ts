// Local sample actors and cases. Case activity goes through the normal RLS policies.
import { randomUUID } from 'node:crypto';
import { eq, inArray, like, sql } from 'drizzle-orm';

import { closePools, withOwner, withRls, type AppUser, type Tx } from '../db/client.js';
import * as t from '../db/schema.js';

const seedDomain = '@caseloop.test';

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
    barRegistration: 'KAR/1234/2014', barCouncil: 'Karnataka State Bar Council',
    specialisations: ['Property Law', 'Civil Law'], experience: 11, languages: ['English', 'Hindi', 'Kannada'],
    cities: ['Bangalore'], qualifications: ['LL.B.', 'LL.M.'], verificationStatus: 'verified' as const,
    bio: 'Tenancy, lease and property title disputes in Bangalore courts.',
  },
  lawyer2: {
    barRegistration: 'KAR/5678/2017', barCouncil: 'Karnataka State Bar Council',
    specialisations: ['Family Law', 'Property Law'], experience: 7, languages: ['English', 'Hindi', 'Urdu'],
    cities: ['Bangalore'], qualifications: ['LL.B.'], verificationStatus: 'verified' as const,
    bio: 'Family settlements and property partition matters.',
  },
  lawyer3: {
    barRegistration: 'KAR/9012/2021', barCouncil: 'Karnataka State Bar Council',
    specialisations: ['Corporate & Commercial'], experience: 3, languages: ['English', 'Kannada'],
    cities: ['Bangalore'], qualifications: ['B.A. LL.B.'], verificationStatus: 'pending' as const,
    bio: 'Startup contracts and commercial agreements.',
  },
};

function emailFor(key: string) {
  return `${key}${seedDomain}`;
}

function guardLocalOnly() {
  if (process.env.NODE_ENV === 'production' || process.env.CASELOOP_DEMO_MODE !== '1') {
    throw new Error('Set CASELOOP_DEMO_MODE=1 outside production to seed local sample data.');
  }
  const url = new URL(process.env.DATABASE_URL ?? 'postgres://localhost/caseloop');
  if (!['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)) {
    throw new Error('Demo fixtures require a loopback database.');
  }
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
  const demoIds: Record<string, string> = {
    client: 'a5e10000-0000-4000-8000-000000000001',
    lawyer: 'a5e10000-0000-4000-8000-000000000002',
  };
  return withOwner(async (tx) => {
    const people: Record<string, AppUser> = {};
    for (const account of seedAccounts) {
      const id = demoIds[account.key] ?? randomUUID();
      await tx.insert(t.users).values({
        id, name: account.name, email: emailFor(account.key), role: account.role, emailVerified: true,
      });
      people[account.key] = { id, role: account.role };
    }
    return people;
  });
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

// Matters reach advocates only by a client's direct request.
async function requestAdvocate(client: AppUser, caseId: string, lawyer: AppUser, note: string | null = null) {
  const expiresAt = new Date(Date.now() + 72 * 3_600_000);
  await withRls(client, async (tx) => {
    await tx.insert(t.engagementRequests).values({ id: randomUUID(), caseId, lawyerId: lawyer.id, note, expiresAt });
    await tx.execute(sql`UPDATE cases SET status='in_review' WHERE id=${caseId} AND status='open'`);
    await recordActivity(tx, caseId, client.id, 'request_sent', 'Request sent to an advocate');
  });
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
  // Envelope storage per ARCHITECTURE-MVP Â§4 â€” never a plaintext column.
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
    title: 'Commercial lease renewal review', category: 'Property Law', city: 'Bangalore',
    assistanceType: 'Contract Review', urgency: 'medium',
    description: 'My shop lease in Indiranagar ends next month. The landlord sent renewal terms with a 30% rent increase and a new lock-in clause. Opposing party: landlord, Mr. D. Kapoor.',
  });
  await requestAdvocate(client, lease, lawyer);
  await requestAdvocate(client, lease, lawyer2);
  const accepted = await sendProposal(lawyer, lease, 'Review the renewal deed, flag unfair clauses and draft a counter-proposal letter.',
    15000, 'One week', [{ label: 'On engagement', amount: '7500.00' }, { label: 'On final letter', amount: '7500.00' }]);
  await sendProposal(lawyer2, lease, 'Review the lease and attend one negotiation meeting.', 22000, 'Two weeks');
  await acceptProposal(client, lease, accepted);
  await sendMessage(client, lease, 'Hello, I have uploaded nothing yet â€” should I send the old lease too?', 180);
  await sendMessage(lawyer, lease, 'Yes please, the 2021 lease and the landlord\'s letter. I will compare the clauses.', 150);
  await sendMessage(client, lease, 'Will do this evening. The landlord wants an answer by Friday.', 30);
  await schedule(lawyer, lease, 'task', 'Upload previous lease and landlord letter', 1, client.id);
  await schedule(lawyer, lease, 'hearing', 'Negotiation meeting with landlord', 1);
  await schedule(lawyer, lease, 'deadline', 'Reply to landlord renewal notice', 4);
  await schedule(lawyer, lease, 'task', 'Draft counter-proposal letter', 3, lawyer.id);
  await schedule(client, lease, 'task', 'Share shop rent receipts', -1, client.id, true);

  // Two proposals waiting for the client's decision.
  const tenancy = await postMatter(client, {
    title: 'Tenant refusing to vacate flat', category: 'Property Law', city: 'Bangalore',
    assistanceType: 'Court Representation', urgency: 'high',
    description: 'My tenant in Koramangala stopped paying rent four months ago and will not vacate after notice. Opposing party: tenant, Mr. S. Verma.',
  });
  await requestAdvocate(client, tenancy, lawyer);
  await requestAdvocate(client, tenancy, lawyer2);
  await sendProposal(lawyer, tenancy, 'Send legal notice and file an eviction suit before the Small Causes Court.', 45000, 'Three to six months',
    [{ label: 'Legal notice', amount: '10000.00' }, { label: 'On filing', amount: '35000.00' }]);
  await sendProposal(lawyer2, tenancy, 'Legal notice and representation through first hearing.', 38000, 'Four months');

  // A request waiting on the demo advocate's reply, shown in their Requests inbox.
  const builder = await postMatter(client, {
    title: 'Consumer complaint against builder', category: 'Civil Law', city: 'Bangalore',
    assistanceType: 'Legal Consultation', urgency: 'low',
    description: 'Possession of my flat is delayed by two years. I want advice on filing before the consumer commission or Karnataka RERA.',
  });
  await requestAdvocate(client, builder, lawyer, 'You were recommended for builder delays. Could you advise on the right forum?');

  // Another client's matter â€” Asha must never see it.
  await postMatter(client2, {
    title: 'Mutual consent divorce', category: 'Family Law', city: 'Bangalore',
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
  console.log('Seeded local demo workspaces.');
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
