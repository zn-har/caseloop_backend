// Zod v4 schemas — the single validation definition shared by API handlers
// and web forms (docs/ARCHITECTURE-MVP.md §3). Import from '@caseloop/core'.

import { z } from 'zod';

import { ASSISTANCE_TYPES, BAR_COUNCILS, INDIAN_CITIES, LANGUAGES, LEGAL_CATEGORIES } from './vocabularies.js';

// ── Shared primitives ────────────────────────────────────────────────────────

export const emailSchema = z.email().max(254);
export const passwordSchema = z
  .string()
  .min(10, 'Use at least 10 characters')
  .max(128);
export const refIdSchema = z
  .string()
  .regex(/^CL-\d{4}-\d{4,}$/, 'Expected a year and a case number of at least four digits');

// ── Accounts ─────────────────────────────────────────────────────────────────

export const signupSchema = z.object({
  email: emailSchema,
  password: passwordSchema,
  name: z.string().min(2).max(120),
  role: z.enum(['client', 'lawyer']),
  /** DPDP: signup is gated on consent; the record is written server-side. */
  consent: z.literal(true),
  tosVersion: z.string().min(1),
  privacyVersion: z.string().min(1),
});

export const lawyerProfileInputSchema = z.object({
  barRegistration: z.string().min(3).max(64),
  barCouncil: z.enum(BAR_COUNCILS),
  specialisations: z.array(z.enum(LEGAL_CATEGORIES)).min(1).max(5),
  experience: z.number().int().min(0).max(60),
  languages: z.array(z.enum(LANGUAGES)).min(1),
  cities: z.array(z.enum(INDIAN_CITIES)).min(1),
  bio: z.string().max(2000).optional(),
  qualifications: z.array(z.string().min(1).max(120)).max(20),
});

export const verificationSubmitSchema = z.object({
  barRegistration: z.string().min(3).max(64),
  barCouncil: z.enum(BAR_COUNCILS),
  /** Proof document storage key (already uploaded via presigned URL). */
  proofDocumentKey: z.string().min(1),
});

export const verificationDecisionSchema = z.object({
  decision: z.enum(['verified', 'rejected']),
  note: z.string().min(1).max(2000),
});

// ── Cases ────────────────────────────────────────────────────────────────────

export const caseCreateSchema = z.object({
  title: z.string().min(5).max(160),
  category: z.enum(LEGAL_CATEGORIES),
  city: z.enum(INDIAN_CITIES),
  assistanceType: z.enum(ASSISTANCE_TYPES),
  urgency: z.enum(['low', 'medium', 'high', 'critical']),
  description: z.string().min(30).max(10_000),
  existingCaseNumber: z.string().max(64).optional(),
});

export const caseUpdateSchema = caseCreateSchema.partial();

// ── Proposals (the matching mechanism) ───────────────────────────────────────

export const feeScheduleRowSchema = z.object({
  title: z.string().min(1).max(160),
  amount: z.number().min(0),
  currency: z.literal('INR'),
  dueOn: z.string().max(80).optional(),
  note: z.string().max(500).optional(),
});

export const proposalCreateSchema = z.object({
  caseId: z.string().min(1),
  scope: z.string().min(30).max(5000),
  fees: z.number().min(0),
  currency: z.literal('INR'),
  timeline: z.string().max(160).optional(),
  deliverables: z.array(z.string().min(1).max(160)).max(20).optional(),
  terms: z.string().max(5000).optional(),
  /** Informational rows only — validated shape has no payment-status field. */
  feeSchedule: z.array(feeScheduleRowSchema).max(20).default([]),
});

export const proposalDecisionSchema = z.object({
  decision: z.enum(['accepted', 'declined']),
});

// ── Collaboration ────────────────────────────────────────────────────────────

export const taskCreateSchema = z.object({
  caseId: z.string().min(1),
  title: z.string().min(2).max(160),
  description: z.string().max(2000).optional(),
  assignedTo: z.string().min(1).optional(),
  priority: z.enum(['low', 'medium', 'high', 'urgent']),
  dueDate: z.iso.datetime().optional(),
});

export const calendarEventCreateSchema = z.object({
  caseId: z.string().min(1).optional(),
  title: z.string().min(2).max(160),
  description: z.string().max(2000).optional(),
  type: z.enum([
    'appointment',
    'consultation',
    'deadline',
    'hearing',
    'meeting',
    'filing',
    'other',
  ]),
  startAt: z.iso.datetime(),
  endAt: z.iso.datetime().optional(),
  isAllDay: z.boolean().default(false),
  location: z.string().max(200).optional(),
});

/** Text-only. No attachments field exists — files go to Case Files. */
export const messageSendSchema = z.object({
  caseId: z.string().min(1),
  threadId: z.string().min(1),
  /** v1 transport: utf8 plaintext. The API wraps it in the envelope
   *  { version: 1, algorithm: 'plain', payload } before storage (§4). */
  body: z.string().min(1).max(5000),
});

export const documentUploadSchema = z.object({
  caseId: z.string().min(1),
  name: z.string().min(1).max(255),
  category: z.string().min(1).max(80),
  mimeType: z.string().max(120),
  size: z.number().int().min(1),
  description: z.string().max(1000).optional(),
});

// ── Type exports ─────────────────────────────────────────────────────────────

export type SignupInput = z.infer<typeof signupSchema>;
export type LawyerProfileInput = z.infer<typeof lawyerProfileInputSchema>;
export type CaseCreateInput = z.infer<typeof caseCreateSchema>;
export type ProposalCreateInput = z.infer<typeof proposalCreateSchema>;
export type TaskCreateInput = z.infer<typeof taskCreateSchema>;
export type CalendarEventCreateInput = z.infer<typeof calendarEventCreateSchema>;
export type MessageSendInput = z.infer<typeof messageSendSchema>;
export type DocumentUploadInput = z.infer<typeof documentUploadSchema>;
