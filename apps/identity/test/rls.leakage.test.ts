import assert from 'node:assert/strict';
import { after, before, describe, it } from 'node:test';
import { inArray, sql } from 'drizzle-orm';

import { appPool, closePools, withOwner, withRls, type Tx } from '../src/db/client.js';
import * as t from '../src/db/schema.js';
import {prepareHearingReminders,deliverHearingReminder} from '../src/reminders/reminders.js';

// ── Fixtures ─────────────────────────────────────────────────────────────────

const ids = {
  clientA: crypto.randomUUID(),
  clientB: crypto.randomUUID(),
  lawyerA: crypto.randomUUID(),
  lawyerB: crypto.randomUUID(),
  admin: crypto.randomUUID(),
  caseA: crypto.randomUUID(),
  caseB: crypto.randomUUID(),
};

const testId = crypto.randomUUID();
const fixtureUsers: string[] = [ids.clientA, ids.clientB, ids.lawyerA, ids.lawyerB, ids.admin];
const fixtureCases: string[] = [ids.caseA, ids.caseB];
const fixtureLawyers: string[] = [ids.lawyerA, ids.lawyerB];

async function seed() {
  await withOwner(async (tx) => {
    await tx.insert(t.users).values([
      { id: ids.clientA, email: `client-a-${testId}@example.test`, name: 'Client A', role: 'client', emailVerified: true },
      { id: ids.clientB, email: `client-b-${testId}@example.test`, name: 'Client B', role: 'client', emailVerified: true },
      { id: ids.lawyerA, email: `lawyer-a-${testId}@example.test`, name: 'Lawyer A', role: 'lawyer', emailVerified: true },
      { id: ids.lawyerB, email: `lawyer-b-${testId}@example.test`, name: 'Lawyer B', role: 'lawyer', emailVerified: true },
      { id: ids.admin, email: `admin-${testId}@example.test`, name: 'Admin', role: 'admin', emailVerified: true },
    ]);

    await tx.insert(t.lawyerProfiles).values([
      {
        userId: ids.lawyerA,
        barRegistration: `MAH/${testId}/2015`,
        barCouncil: 'Bar Council of Maharashtra and Goa',
        specialisations: ['Family Law'],
        experience: 8,
        languages: ['English', 'Marathi'],
        cities: ['Mumbai'],
        qualifications: ['LL.B.'],
        verificationStatus: 'verified',
      },
      {
        userId: ids.lawyerB,
        barRegistration: `DEL/${testId}/2018`,
        barCouncil: 'Bar Council of Delhi',
        specialisations: ['Property Law'],
        experience: 4,
        languages: ['English', 'Hindi'],
        cities: ['Delhi'],
        qualifications: ['LL.B.'],
        verificationStatus: 'pending',
      },
    ]);

    await tx.insert(t.cases).values([
      {
        id: ids.caseA,
        refId: `TEST-${testId}-A`,
        title: 'Case A — custody matter',
        category: 'Family Law',
        city: 'Mumbai',
        assistanceType: 'Court Representation',
        urgency: 'high',
        description: 'Custody and guardianship dispute. Opposing party: spouse.',
        status: 'open',
        clientId: ids.clientA,
      },
      {
        id: ids.caseB,
        refId: `TEST-${testId}-B`,
        title: 'Case B — property dispute',
        category: 'Property Law',
        city: 'Delhi',
        assistanceType: 'Legal Consultation',
        urgency: 'medium',
        description: 'Title dispute over inherited land. Opposing party: sibling.',
        status: 'open',
        clientId: ids.clientB,
      },
    ]);

    await tx.insert(t.caseMembers).values([
      { caseId: ids.caseA, userId: ids.clientA, memberRole: 'client' },
      { caseId: ids.caseA, userId: ids.lawyerA, memberRole: 'advocate' },
      { caseId: ids.caseB, userId: ids.clientB, memberRole: 'client' },
    ]);

    await tx.insert(t.documents).values([
      {
        caseId: ids.caseA,
        name: 'marriage-certificate.pdf',
        category: 'identity',
        mimeType: 'application/pdf',
        size: 120_000,
        storageKey: `cases/${ids.caseA}/marriage-certificate.pdf`,
        uploadedBy: ids.clientA,
      },
      {
        caseId: ids.caseB,
        name: 'title-deed.pdf',
        category: 'property',
        mimeType: 'application/pdf',
        size: 240_000,
        storageKey: `cases/${ids.caseB}/title-deed.pdf`,
        uploadedBy: ids.clientB,
      },
    ]);

    await tx.insert(t.timelineEvents).values([
      {
        caseId: ids.caseA,
        type: 'system',
        category: 'case',
        title: 'Case created',
        actorUserId: ids.clientA,
      },
      {
        caseId: ids.caseB,
        type: 'system',
        category: 'case',
        title: 'Case created',
        actorUserId: ids.clientB,
      },
    ]);

    await tx.insert(t.caseExternalRefs).values([
      {
        caseId: ids.caseA,
        kind: 'cnr',
        value: 'MHMU010123452021',
        createdBy: ids.clientA,
      },
    ]);

    const messageId = crypto.randomUUID();
    await tx.insert(t.messages).values({id:messageId,caseId:ids.caseA,senderId:ids.lawyerA,
      envelope:{version:1,algorithm:'plain',payload:'VGVzdA=='}});
    await tx.insert(t.messageReads).values({messageId,readerId:ids.clientA});
    await tx.insert(t.calendarEntries).values({id:crypto.randomUUID(),caseId:ids.caseA,title:'Fixture hearing',
      kind:'hearing',dueAt:new Date(Date.now()+86400000),createdBy:ids.lawyerA});
    await tx.insert(t.proposals).values({id:crypto.randomUUID(),caseId:ids.caseA,lawyerId:ids.lawyerA,
      scope:'Fixture review',feesPaise:100,timeline:'One day'});
    await tx.insert(t.engagementRequests).values({id:crypto.randomUUID(),caseId:ids.caseA,lawyerId:ids.lawyerA,
      expiresAt:new Date(Date.now()+86400000)});

    await tx.insert(t.auditLogs).values([
      {
        actorUserId: ids.admin,
        action: 'test.seed',
        entityType: 'system',
        entityId: 'fixture',
      },
    ]);

    await tx.insert(t.events).values([
      { userId: ids.clientA, name: 'job_posted', caseId: ids.caseA },
      { userId: ids.clientB, name: 'job_posted', caseId: ids.caseB },
    ]);

    await tx.insert(t.consentRecords).values([
      { userId: ids.clientA, tosVersion: '1.0', privacyVersion: '1.0' },
    ]);

    await tx.insert(t.dataDeletionRequests).values([
      { userId: ids.clientB, status: 'requested' },
    ]);
  });
}

// ── Actor helpers ────────────────────────────────────────────────────────────

const asClientA = <T,>(fn: (tx: Tx) => Promise<T>) =>
  withRls({ id: ids.clientA, role: 'client' }, fn);
const asClientB = <T,>(fn: (tx: Tx) => Promise<T>) =>
  withRls({ id: ids.clientB, role: 'client' }, fn);
const asLawyerA = <T,>(fn: (tx: Tx) => Promise<T>) =>
  withRls({ id: ids.lawyerA, role: 'lawyer' }, fn);
const asAdmin = <T,>(fn: (tx: Tx) => Promise<T>) =>
  withRls({ id: ids.admin, role: 'admin' }, fn);

// ── The suite ────────────────────────────────────────────────────────────────

before(async () => {
  // Clear error if the stack isn't up.
  await appPool.query('SELECT 1');
  await seed();
});

after(async () => {
  try {
    await withOwner(async (tx) => {
      await tx.delete(t.auditLogs).where(inArray(t.auditLogs.actorUserId, fixtureUsers));
      await tx.delete(t.events).where(inArray(t.events.userId, fixtureUsers));
      await tx.delete(t.cases).where(inArray(t.cases.id, fixtureCases));
      await tx.delete(t.users).where(inArray(t.users.id, fixtureUsers));
    });
  } finally {
    await closePools();
  }
});

describe('case-scoped tables: unrelated user sees ZERO rows', () => {
  // The doc's named test: "an unrelated authenticated user receives zero rows
  // from every case-scoped table". Client B is unrelated to case A.
  it('cases', async () => {
    const rows = await asClientB((tx) => tx.select().from(t.cases));
    assert.deepEqual(rows.map((r) => r.id), [ids.caseB]);
  });

  it('case_members', async () => {
    const rows = await asClientB((tx) => tx.select().from(t.caseMembers));
    for (const r of rows) assert.equal(r.caseId, ids.caseB);
  });

  it('documents', async () => {
    const rows = await asClientB((tx) => tx.select().from(t.documents));
    for (const r of rows) assert.equal(r.caseId, ids.caseB);
  });

  it('timeline_events', async () => {
    const rows = await asClientB((tx) => tx.select().from(t.timelineEvents));
    for (const r of rows) assert.equal(r.caseId, ids.caseB);
  });

  it('case_external_refs', async () => {
    const rows = await asClientB((tx) => tx.select().from(t.caseExternalRefs));
    assert.equal(rows.length, 0);
  });

  it('an unrelated client cannot read direct requests, proposals, messages, read receipts or calendar entries',async()=>{
    await asClientB(async tx=>{
      assert.equal((await tx.select().from(t.engagementRequests)).length,0);
      assert.equal((await tx.execute(sql`SELECT * FROM app.requested_matters`)).rows.length,0);
      assert.equal((await tx.select().from(t.proposals)).length,0);
      assert.equal((await tx.select().from(t.messages)).length,0);
      assert.equal((await tx.select().from(t.messageReads)).length,0);
      assert.equal((await tx.select().from(t.calendarEntries)).length,0);
    });
  });
  it('tomorrow’s hearing creates one reminder per member and email retries do not repeat a successful delivery',async()=>{
    const reminders=await prepareHearingReminders(ids.caseA);
    assert.equal(reminders.length,2);
    assert.deepEqual(await prepareHearingReminders(ids.caseA),reminders);
    assert.equal((await asClientB(tx=>tx.select().from(t.hearingReminders))).length,0);
    assert.equal((await asClientA(tx=>tx.select().from(t.hearingReminders))).length,1);
    const delivered:string[]=[];
    for(const reminder of [...reminders,...reminders]){
      await deliverHearingReminder(reminder,'http://localhost:3000',async email=>{delivered.push(email);});
    }
    assert.equal(new Set(delivered).size,2);
    assert.equal(delivered.length,2);
  });
});

describe('member visibility', () => {
  it('engaged advocate (member) sees their case', async () => {
    const rows = await asLawyerA((tx) => tx.select().from(t.cases));
    assert.deepEqual(rows.map((r) => r.id), [ids.caseA]);
  });

  it('client sees their own case and its members', async () => {
    const members = await asClientA((tx) => tx.select().from(t.caseMembers));
    assert.deepEqual(
      members.map((m) => m.userId).sort(),
      [ids.clientA, ids.lawyerA].sort(),
    );
  });

  it('admin sees all cases', async () => {
    const rows = await asAdmin((tx) => tx.select().from(t.cases));
    assert.deepEqual(rows.map((row) => row.id).filter((id) => fixtureCases.includes(id)).sort(), [...fixtureCases].sort());
  });
});

describe('users table isolation', () => {
  it('one client cannot read another user’s row', async () => {
    const rows = await asClientA((tx) => tx.select().from(t.users));
    assert.deepEqual(rows.map((r) => r.id), [ids.clientA]);
  });

  it('admin reads all users', async () => {
    const rows = await asAdmin((tx) => tx.select().from(t.users));
    assert.deepEqual(rows.map((row) => row.id).filter((id) => fixtureUsers.includes(id)).sort(), [...fixtureUsers].sort());
  });
});

describe('lawyer_profiles: unverified profiles hidden from the directory', () => {
  it('client sees only verified profiles (plus none of their own)', async () => {
    const rows = await asClientA((tx) => tx.select().from(t.lawyerProfiles));
    assert.deepEqual(rows.map((r) => r.userId).filter((id) => fixtureLawyers.includes(id)), [ids.lawyerA]);
  });

  it('pending lawyer sees own profile plus the verified directory', async () => {
    const rows = await withRls({ id: ids.lawyerB, role: 'lawyer' }, (tx) =>
      tx.select().from(t.lawyerProfiles),
    );
    // Own (pending) profile + lawyer A's verified profile from the directory.
    assert.deepEqual(rows.map((r) => r.userId).filter((id) => fixtureLawyers.includes(id)).sort(), [...fixtureLawyers].sort());
  });
});

describe('privileged tables', () => {
  it('audit_logs unreadable by non-admin', async () => {
    const rows = await asClientA((tx) => tx.select().from(t.auditLogs));
    assert.equal(rows.length, 0);
    const adminRows = await asAdmin((tx) => tx.select().from(t.auditLogs));
    assert.ok(adminRows.some((row) => row.actorUserId === ids.admin && row.action === 'test.seed'));
  });

  it('events unreadable by non-admin (founder-only funnel data)', async () => {
    const rows = await asClientA((tx) => tx.select().from(t.events));
    assert.equal(rows.length, 0);
  });

  it('another user’s consent records are invisible', async () => {
    const rows = await asClientB((tx) => tx.select().from(t.consentRecords));
    assert.equal(rows.length, 0);
  });

  it('another user’s deletion requests are invisible', async () => {
    const rows = await asClientA((tx) => tx.select().from(t.dataDeletionRequests));
    assert.equal(rows.length, 0);
  });
});

describe('write isolation', () => {
  it('client CANNOT upload a document into a case they do not belong to', async () => {
    await assert.rejects(
      asClientB((tx) =>
        tx.insert(t.documents).values({
          caseId: ids.caseA,
          name: 'intrusion.pdf',
          category: 'other',
          size: 1,
          storageKey: `cases/${ids.caseA}/intrusion.pdf`,
          uploadedBy: ids.clientB,
        }),
      ),
    );
  });

  it('client CANNOT add themselves as a member of someone else’s case', async () => {
    await assert.rejects(
      asClientB((tx) =>
        tx
          .insert(t.caseMembers)
          .values({ caseId: ids.caseA, userId: ids.clientB, memberRole: 'client' }),
      ),
    );
  });

  it('member CAN upload into their own case', async () => {
    await asClientA((tx) =>
      tx.insert(t.documents).values({
        caseId: ids.caseA,
        name: 'own-upload.pdf',
        category: 'other',
        size: 5,
        storageKey: `cases/${ids.caseA}/own-upload.pdf`,
        uploadedBy: ids.clientA,
      }),
    );
    const rows = await asClientA((tx) => tx.select().from(t.documents));
    assert.ok(rows.some((r) => r.name === 'own-upload.pdf'));
  });

  it('client CANNOT create a case claiming another client_id', async () => {
    await assert.rejects(
      asClientB((tx) =>
        tx.insert(t.cases).values({
          refId: `TEST-${testId}-UNAUTHORIZED`,
          title: 'Hijacked case',
          category: 'Family Law',
          city: 'Mumbai',
          assistanceType: 'Legal Consultation',
          urgency: 'low',
          description: 'Attempting to create a case attributed to client A.',
          status: 'open',
          clientId: ids.clientA,
        }),
      ),
    );
  });

  it('non-member CANNOT append a timeline event to someone else’s case', async () => {
    await assert.rejects(
      asClientB((tx) =>
        tx.insert(t.timelineEvents).values({
          caseId: ids.caseA,
          type: 'user',
          category: 'note',
          title: 'Injected event',
          actorUserId: ids.clientB,
        }),
      ),
    );
  });
});
