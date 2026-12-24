// CaseLoop Phase 1 schema (docs/ARCHITECTURE-MVP.md §6 Phase 1).
//
// Rules encoded here:
//   - `case_members` is the SINGLE authorization source for case access.
//     Never infer access from cases.client_id / cases.lawyer_id in queries.
//   - `organisations` is reserved (multi-seat firms) — no UI, no policies.
//   - No client_profiles (folded into users); no case_parties (free text
//     inside cases.description).
//   - All timestamps are timestamptz. All ids are uuid v4 (gen_random_uuid).
//
// This file only types the queries of the Node code (worker, seed, leakage suite).
// Tables and RLS are created from apps/caseloop_api/db: after adding a migration
// there, mirror the change here if Node code uses the table.

import {
  bigint,
  boolean,
  index,
  integer,
  jsonb,
  pgEnum,
  pgTable,
  text,
  timestamp,
  uniqueIndex,
  uuid,
} from 'drizzle-orm/pg-core';

// ── Enums ────────────────────────────────────────────────────────────────────

export const userRole = pgEnum('user_role', ['client', 'lawyer', 'admin']);
export const caseStatus = pgEnum('case_status', [
  'draft',
  'open',
  'in_review',
  'engaged',
  'active',
  'on_hold',
  'closed',
  'cancelled',
]);
export const verificationStatus = pgEnum('verification_status', [
  'unverified',
  'pending',
  'verified',
  'rejected',
]);
export const lawyerAvailability = pgEnum('lawyer_availability', [
  'available',
  'busy',
  'unavailable',
]);
export const caseUrgency = pgEnum('case_urgency', ['low', 'medium', 'high', 'critical']);
export const memberRole = pgEnum('member_role', ['client', 'advocate', 'observer']);
export const timelineEventType = pgEnum('timeline_event_type', ['system', 'user']);
export const externalRefKind = pgEnum('external_ref_kind', ['cnr', 'case_number', 'other']);
export const deletionRequestStatus = pgEnum('deletion_request_status', [
  'requested',
  'in_progress',
  'completed',
  'cancelled',
]);

// ── Identity (Better Auth compatible, plural table names) ────────────────────

export const users = pgTable(
  'users',
  {
    id: uuid('id').primaryKey().defaultRandom(),
    email: text('email').notNull(),
    emailVerified: boolean('email_verified').notNull().default(false),
    name: text('name').notNull(),
    role: userRole('role').notNull().default('client'),
    phone: text('phone'),
    avatar: text('avatar'),
    isActive: boolean('is_active').notNull().default(true),
    twoFactorEnabled: boolean('two_factor_enabled').notNull().default(false),
    totpSecret: text('totp_secret'), // required for lawyer + admin (Phase 1 auth)
    createdAt: timestamp('created_at', { withTimezone: true }).notNull().defaultNow(),
    updatedAt: timestamp('updated_at', { withTimezone: true }).notNull().defaultNow(),
    lastLoginAt: timestamp('last_login_at', { withTimezone: true }),
    // Password lockout: repeated wrong passwords pause sign-in for this account.
    failedLoginCount: integer('failed_login_count').notNull().default(0),
    lockedUntil: timestamp('locked_until', { withTimezone: true }),
  },
  (t) => [uniqueIndex('users_email_key').on(t.email)],
);

// Better Auth "account": one row per credential/identity (providerId 'credential' for passwords).
export const accounts = pgTable(
  'accounts',
  {
    id: uuid('id').primaryKey().defaultRandom(),
    userId: uuid('user_id')
      .notNull()
      .references(() => users.id, { onDelete: 'cascade' }),
    provider: text('provider').notNull(), // 'credential' | future OAuth
    providerAccountId: text('provider_account_id').notNull(),
    passwordHash: text('password_hash'),
    createdAt: timestamp('created_at', { withTimezone: true }).notNull().defaultNow(),
    updatedAt: timestamp('updated_at', { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [
    uniqueIndex('accounts_provider_account_key').on(t.provider, t.providerAccountId),
    index('accounts_user_id_idx').on(t.userId),
  ],
);

export const sessions = pgTable(
  'sessions',
  {
    id: uuid('id').primaryKey().defaultRandom(),
    userId: uuid('user_id')
      .notNull()
      .references(() => users.id, { onDelete: 'cascade' }),
    token: text('token').notNull(),
    mfaVerified: boolean('mfa_verified').notNull().default(false),
    expiresAt: timestamp('expires_at', { withTimezone: true }).notNull(),
    ipAddress: text('ip_address'),
    userAgent: text('user_agent'),
    createdAt: timestamp('created_at', { withTimezone: true }).notNull().defaultNow(),
    updatedAt: timestamp('updated_at', { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [uniqueIndex('sessions_token_key').on(t.token), index('sessions_user_id_idx').on(t.userId)],
);

export const twoFactors = pgTable('two_factors', {
  id: uuid('id').primaryKey().defaultRandom(),
  userId: uuid('user_id').notNull().references(() => users.id, { onDelete: 'cascade' }),
  secret: text('secret').notNull(),
  backupCodes: text('backup_codes').notNull(),
  verified: boolean('verified').notNull().default(true),
  failedVerificationCount: integer('failed_verification_count').notNull().default(0),
  lockedUntil: timestamp('locked_until', { withTimezone: true }),
  // Last accepted 30-second TOTP step, so an intercepted code cannot be replayed.
  lastUsedStep: integer('last_used_step'),
}, (table) => [uniqueIndex('two_factors_user_id_key').on(table.userId)]);

// Email verification / password-reset tokens (transport-agnostic).
export const verifications = pgTable(
  'verifications',
  {
    id: uuid('id').primaryKey().defaultRandom(),
    identifier: text('identifier').notNull(), // email or user id
    token: text('token').notNull(),
    kind: text('kind'),
    // Single-use context for the token, e.g. the SSO nonce and PKCE verifier.
    payload: jsonb('payload'),
    expiresAt: timestamp('expires_at', { withTimezone: true }).notNull(),
    consumedAt: timestamp('consumed_at', { withTimezone: true }),
    createdAt: timestamp('created_at', { withTimezone: true }).notNull().defaultNow(),
    updatedAt: timestamp('updated_at', { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [uniqueIndex('verifications_token_key').on(t.token)],
);

// ── Lawyer verification ──────────────────────────────────────────────────────

export const lawyerProfiles = pgTable('lawyer_profiles', {
  userId: uuid('user_id')
    .primaryKey()
    .references(() => users.id, { onDelete: 'cascade' }),
  barRegistration: text('bar_registration').notNull(),
  barCouncil: text('bar_council').notNull(),
  specialisations: text('specialisations').array().notNull(),
  experience: integer('experience').notNull().default(0),
  languages: text('languages').array().notNull(),
  cities: text('cities').array().notNull(),
  bio: text('bio'),
  qualifications: text('qualifications').array().notNull().default([]),
  availability: lawyerAvailability('availability').notNull().default('available'),
  verificationStatus: verificationStatus('verification_status').notNull().default('unverified'),
  verificationNote: text('verification_note'), // single admin note
  proofDocumentKey: text('proof_document_key'), // object-storage key
  submittedAt: timestamp('submitted_at', { withTimezone: true }),
  reviewedBy: uuid('reviewed_by').references(() => users.id, { onDelete: 'set null' }),
  reviewedAt: timestamp('reviewed_at', { withTimezone: true }),
  createdAt: timestamp('created_at', { withTimezone: true }).notNull().defaultNow(),
  updatedAt: timestamp('updated_at', { withTimezone: true }).notNull().defaultNow(),
});

// Reserved for multi-seat firm accounts — never queried by MVP features.
export const organisations = pgTable('organisations', {
  id: uuid('id').primaryKey().defaultRandom(),
  name: text('name').notNull(),
  createdAt: timestamp('created_at', { withTimezone: true }).notNull().defaultNow(),
});

// ── Case spine ───────────────────────────────────────────────────────────────

export const cases = pgTable(
  'cases',
  {
    id: uuid('id').primaryKey().defaultRandom(),
    refId: text('ref_id').notNull(), // CL-YYYY-NNNN, human-facing, deep links
    title: text('title').notNull(),
    category: text('category').notNull(),
    city: text('city').notNull(),
    assistanceType: text('assistance_type').notNull(),
    urgency: caseUrgency('urgency').notNull().default('medium'),
    // Opposing party is free text *inside* the description (MVP decision).
    description: text('description').notNull(),
    existingCaseNumber: text('existing_case_number'),
    status: caseStatus('status').notNull().default('draft'),
    clientId: uuid('client_id')
      .notNull()
      .references(() => users.id, { onDelete: 'restrict' }),
    // Set on engagement acceptance; authorization ALWAYS goes via case_members.
    lawyerId: uuid('lawyer_id').references(() => users.id, { onDelete: 'set null' }),
    createdAt: timestamp('created_at', { withTimezone: true }).notNull().defaultNow(),
    updatedAt: timestamp('updated_at', { withTimezone: true }).notNull().defaultNow(),
    lastActivityAt: timestamp('last_activity_at', { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [
    uniqueIndex('cases_ref_id_key').on(t.refId),
    index('cases_client_id_idx').on(t.clientId),
    index('cases_status_idx').on(t.status),
    index('cases_category_city_idx').on(t.category, t.city),
  ],
);

export const caseMembers = pgTable(
  'case_members',
  {
    id: uuid('id').primaryKey().defaultRandom(),
    caseId: uuid('case_id')
      .notNull()
      .references(() => cases.id, { onDelete: 'cascade' }),
    userId: uuid('user_id')
      .notNull()
      .references(() => users.id, { onDelete: 'cascade' }),
    memberRole: memberRole('member_role').notNull(),
    invitedBy: uuid('invited_by').references(() => users.id, { onDelete: 'set null' }),
    joinedAt: timestamp('joined_at', { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [
    uniqueIndex('case_members_case_user_key').on(t.caseId, t.userId),
    index('case_members_user_id_idx').on(t.userId),
  ],
);

// A client's direct request asking one advocate to take on a matter.
// Status records only what the proposals table cannot: requested, declined
// (by the advocate), withdrawn (by the client), closed (another advocate was
// engaged). "Proposal sent" is derived from proposals, never stored twice.
// A request with no reply lapses at expires_at; that is derived too.
export const engagementRequests = pgTable('engagement_requests', {
  id: uuid('id').primaryKey(),
  caseId: uuid('case_id').notNull().references(() => cases.id, { onDelete: 'cascade' }),
  lawyerId: uuid('lawyer_id').notNull().references(() => users.id, { onDelete: 'cascade' }),
  note: text('note'),
  status: text('status').notNull().default('requested'),
  declineReason: text('decline_reason'),
  createdAt: timestamp('created_at', { withTimezone: true }).notNull().defaultNow(),
  expiresAt: timestamp('expires_at', { withTimezone: true }).notNull(),
  respondedAt: timestamp('responded_at', { withTimezone: true }),
}, t => [
  uniqueIndex('engagement_request_case_lawyer').on(t.caseId, t.lawyerId),
  index('engagement_request_lawyer_idx').on(t.lawyerId),
]);

export const proposals = pgTable('proposals', {
  id: uuid('id').primaryKey(),
  caseId: uuid('case_id').notNull().references(() => cases.id, { onDelete: 'cascade' }),
  lawyerId: uuid('lawyer_id').notNull().references(() => users.id),
  scope: text('scope').notNull(),
  feesPaise: bigint('fees_paise', {mode:'number'}).notNull(),
  timeline: text('timeline').notNull(),
  feeSchedule: jsonb('fee_schedule').notNull().default([]),
  status: text('status').notNull().default('submitted'),
  createdAt: timestamp('created_at', {withTimezone:true}).notNull().defaultNow(),
}, t => [uniqueIndex('proposal_case_lawyer').on(t.caseId,t.lawyerId)]);

export const messages = pgTable('messages', {
  id: uuid('id').primaryKey(),
  caseId: uuid('case_id').notNull().references(() => cases.id, {onDelete:'cascade'}),
  senderId: uuid('sender_id').notNull().references(() => users.id),
  envelope: jsonb('envelope').notNull(),
  createdAt: timestamp('created_at', {withTimezone:true}).notNull().defaultNow(),
}, t => [index('message_case_time').on(t.caseId,t.createdAt)]);

export const calendarEntries = pgTable('calendar_entries', {
  id: uuid('id').primaryKey(),
  caseId: uuid('case_id').notNull().references(() => cases.id, {onDelete:'cascade'}),
  kind: text('kind').notNull(),
  title: text('title').notNull(),
  dueAt: timestamp('due_at', {withTimezone:true}).notNull(),
  assignedTo: uuid('assigned_to').references(() => users.id),
  completed: boolean('completed').notNull().default(false),
  createdBy: uuid('created_by').notNull().references(() => users.id),
}, t => [index('calendar_case_due').on(t.caseId,t.dueAt)]);

export const messageReads = pgTable('message_reads', {
  messageId: uuid('message_id').notNull().references(() => messages.id, {onDelete:'cascade'}),
  readerId: uuid('reader_id').notNull().references(() => users.id, {onDelete:'cascade'}),
  readAt: timestamp('read_at', {withTimezone:true}).notNull().defaultNow(),
}, t => [uniqueIndex('message_reader_key').on(t.messageId,t.readerId)]);

export const hearingReminders = pgTable('hearing_reminders', {
  id: uuid('id').primaryKey().defaultRandom(),
  entryId: uuid('entry_id').notNull().references(() => calendarEntries.id, {onDelete:'cascade'}),
  recipientId: uuid('recipient_id').notNull().references(() => users.id, {onDelete:'cascade'}),
  emailSentAt: timestamp('email_sent_at', {withTimezone:true}),
  createdAt: timestamp('created_at', {withTimezone:true}).notNull().defaultNow(),
}, t => [uniqueIndex('hearing_recipient_key').on(t.entryId,t.recipientId)]);

export const documents = pgTable(
  'documents',
  {
    id: uuid('id').primaryKey().defaultRandom(),
    caseId: uuid('case_id')
      .notNull()
      .references(() => cases.id, { onDelete: 'cascade' }),
    name: text('name').notNull(),
    category: text('category').notNull(),
    mimeType: text('mime_type'),
    size: bigint('size', { mode: 'number' }).notNull(),
    storageKey: text('storage_key').notNull(), // per-case prefix, never public
    uploaded: boolean('uploaded').notNull().default(true),
    uploadedBy: uuid('uploaded_by')
      .notNull()
      .references(() => users.id, { onDelete: 'restrict' }),
    description: text('description'),
    createdAt: timestamp('created_at', { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index('documents_case_id_idx').on(t.caseId)],
);

export const timelineEvents = pgTable(
  'timeline_events',
  {
    id: uuid('id').primaryKey().defaultRandom(),
    caseId: uuid('case_id')
      .notNull()
      .references(() => cases.id, { onDelete: 'cascade' }),
    type: timelineEventType('type').notNull().default('system'),
    category: text('category').notNull(),
    title: text('title').notNull(),
    description: text('description'),
    actorUserId: uuid('actor_user_id').references(() => users.id, { onDelete: 'set null' }),
    source: text('source'),
    metadata: jsonb('metadata'),
    createdAt: timestamp('created_at', { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index('timeline_events_case_id_idx').on(t.caseId, t.createdAt)],
);

// Written by state-machine transitions; no admin viewer in MVP, rows exist for audit.
export const auditLogs = pgTable(
  'audit_logs',
  {
    id: uuid('id').primaryKey().defaultRandom(),
    actorUserId: uuid('actor_user_id').references(() => users.id, { onDelete: 'set null' }),
    action: text('action').notNull(),
    entityType: text('entity_type').notNull(),
    entityId: text('entity_id').notNull(),
    details: jsonb('details'),
    ipAddress: text('ip_address'),
    createdAt: timestamp('created_at', { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index('audit_logs_entity_idx').on(t.entityType, t.entityId)],
);

// ── DPDP 2023 compliance ─────────────────────────────────────────────────────

export const consentRecords = pgTable(
  'consent_records',
  {
    id: uuid('id').primaryKey().defaultRandom(),
    userId: uuid('user_id')
      .notNull()
      .references(() => users.id, { onDelete: 'cascade' }),
    tosVersion: text('tos_version').notNull(),
    privacyVersion: text('privacy_version').notNull(),
    ipAddress: text('ip_address'),
    consentedAt: timestamp('consented_at', { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index('consent_records_user_id_idx').on(t.userId)],
);

export const dataDeletionRequests = pgTable('data_deletion_requests', {
  id: uuid('id').primaryKey().defaultRandom(),
  userId: uuid('user_id')
    .notNull()
    .references(() => users.id, { onDelete: 'cascade' }),
  status: deletionRequestStatus('status').notNull().default('requested'),
  requestedAt: timestamp('requested_at', { withTimezone: true }).notNull().defaultNow(),
  completedAt: timestamp('completed_at', { withTimezone: true }),
});

export const caseExternalRefs = pgTable(
  'case_external_refs',
  {
    id: uuid('id').primaryKey().defaultRandom(),
    caseId: uuid('case_id')
      .notNull()
      .references(() => cases.id, { onDelete: 'cascade' }),
    kind: externalRefKind('kind').notNull(),
    value: text('value').notNull(),
    createdBy: uuid('created_by').references(() => users.id, { onDelete: 'set null' }),
    createdAt: timestamp('created_at', { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index('case_external_refs_case_id_idx').on(t.caseId)],
);

// ── Funnel events ────────────────────────────────────────────────────────────
// job_posted → proposal_sent → proposal_accepted (→ case_completed)

export const events = pgTable(
  'events',
  {
    id: uuid('id').primaryKey().defaultRandom(),
    userId: uuid('user_id').references(() => users.id, { onDelete: 'set null' }),
    name: text('name').notNull(),
    caseId: uuid('case_id').references(() => cases.id, { onDelete: 'set null' }),
    properties: jsonb('properties'),
    createdAt: timestamp('created_at', { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index('events_name_created_idx').on(t.name, t.createdAt)],
);
