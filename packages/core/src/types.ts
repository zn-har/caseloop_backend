// CaseLoop domain types — moved from the prototype's src/lib/types.ts.
// Adjusted to MVP scope (docs/ARCHITECTURE-MVP.md §2):
//   - Payments dropped: no PaymentStatus, no ledger, no escrow states.
//     Proposal fee-schedule rows are *informational terms only*.
//   - Messages are text-only; bodies stored as opaque envelopes (§4) so the
//     Phase 3 E2EE (MLS) adoption needs no schema change.
//   - ClientProfile folded into User (MVP schema: no client_profiles table).
// This package must stay free of I/O: no fetch, no DB, no framework imports.

export type UserRole = 'client' | 'lawyer' | 'admin';

export type CaseStatus =
  | 'draft'
  | 'open'
  | 'in_review'
  | 'engaged'
  | 'active'
  | 'on_hold'
  | 'closed'
  | 'cancelled';

export type ProposalStatus =
  | 'draft'
  | 'submitted'
  | 'accepted'
  | 'declined'
  | 'withdrawn'
  | 'expired';

export type EngagementStatus =
  | 'requested'
  | 'proposal_sent'
  | 'accepted'
  | 'completed'
  | 'declined'
  | 'withdrawn';

export type VerificationStatus = 'unverified' | 'pending' | 'verified' | 'rejected';

export type TaskStatus = 'pending' | 'in_progress' | 'completed' | 'cancelled';

export type TaskPriority = 'low' | 'medium' | 'high' | 'urgent';

export type CaseUrgency = 'low' | 'medium' | 'high' | 'critical';

export type NotificationType =
  | 'case'
  | 'proposal'
  | 'engagement'
  | 'message'
  | 'document'
  | 'calendar'
  | 'task'
  | 'verification'
  | 'system';

export type LawyerAvailability = 'available' | 'busy' | 'unavailable';

export interface User {
  id: string;
  email: string;
  name: string;
  role: UserRole;
  phone?: string;
  avatar?: string;
  isActive: boolean;
  createdAt: string;
  lastLogin?: string;
}

export interface LawyerProfile {
  userId: string;
  barRegistration: string;
  barCouncil: string;
  specialisations: string[];
  experience: number;
  languages: string[];
  cities: string[];
  bio?: string;
  qualifications: string[];
  availability: LawyerAvailability;
  verificationStatus: VerificationStatus;
  verificationNotes?: string;
}

export interface Case {
  id: string;
  /** Human-facing reference, e.g. "CL-2026-4521". Used in deep links and notifications. */
  refId: string;
  title: string;
  category: string;
  description: string;
  /** Opposing party is free text *within* the description (MVP: no case_parties table). */
  city: string;
  assistanceType: string;
  urgency: CaseUrgency;
  existingCaseNumber?: string;
  status: CaseStatus;
  clientId: string;
  /** Set when an engagement is accepted; authorization goes through case_members, never this column. */
  lawyerId?: string;
  createdAt: string;
  updatedAt: string;
  lastActivity: string;
}

export interface EngagementRequest {
  id: string;
  caseId: string;
  clientId: string;
  lawyerId: string;
  status: EngagementStatus;
  message?: string;
  createdAt: string;
  updatedAt: string;
}

/** Informational fee terms inside a proposal — "₹10k on filing, ₹40k on order".
 *  Deliberately carries NO payment status: parties settle fees themselves. */
export interface FeeScheduleRow {
  title: string;
  amount: number;
  currency: string;
  /** When the amount is due, e.g. "on filing", "on order", "monthly". */
  dueOn?: string;
  note?: string;
}

export interface Proposal {
  id: string;
  caseId: string;
  lawyerId: string;
  clientId: string;
  scope: string;
  fees: number;
  currency: string;
  timeline?: string;
  deliverables?: string[];
  terms?: string;
  feeSchedule: FeeScheduleRow[];
  status: ProposalStatus;
  createdAt: string;
  updatedAt: string;
  respondedAt?: string;
}

export interface Document {
  id: string;
  caseId: string;
  name: string;
  category: string;
  size: number;
  mimeType?: string;
  /** Per-case object-storage key. Bytes are never served from the app origin. */
  storageKey: string;
  uploadedBy: string;
  uploadedAt: string;
  description?: string;
}

/** Opaque message body (§4 constraint 1). v1 = "plain" utf8; v2 = "mls" ciphertext.
 *  Read paths must switch on `algorithm`, never assume plaintext. */
export interface MessageEnvelope {
  version: number;
  algorithm: 'plain' | 'mls';
  payload: Uint8Array;
}

export interface Message {
  id: string;
  caseId: string;
  threadId: string;
  senderId: string;
  body: MessageEnvelope;
  createdAt: string;
}

export interface MessageRead {
  messageId: string;
  /** Booleans and timestamps only — never content-derived state (§4 constraint 4). */
  readerId: string;
  readAt: string;
}

export interface TimelineEvent {
  id: string;
  caseId: string;
  type: 'system' | 'user';
  category: string;
  title: string;
  description?: string;
  userId?: string;
  source?: string;
  createdAt: string;
  metadata?: Record<string, string>;
}

export interface Task {
  id: string;
  caseId: string;
  title: string;
  description?: string;
  createdBy: string;
  assignedTo?: string;
  status: TaskStatus;
  priority: TaskPriority;
  dueDate?: string;
  completedAt?: string;
  createdAt: string;
}

export type CalendarEventType =
  | 'appointment'
  | 'consultation'
  | 'deadline'
  | 'hearing'
  | 'meeting'
  | 'filing'
  | 'other';

export interface CalendarEvent {
  id: string;
  caseId?: string;
  title: string;
  description?: string;
  type: CalendarEventType;
  startAt: string;
  endAt?: string;
  isAllDay: boolean;
  location?: string;
  createdBy: string;
  createdAt: string;
}

export interface Notification {
  id: string;
  userId: string;
  type: NotificationType;
  title: string;
  /** Generic by design — never a message-content preview (§4 constraint 3). */
  message: string;
  link?: string;
  isRead: boolean;
  createdAt: string;
}

export interface AuditLog {
  id: string;
  userId?: string;
  action: string;
  entityType: string;
  entityId: string;
  details?: Record<string, unknown>;
  ipAddress?: string;
  createdAt: string;
}

/** Funnel event: job_posted → proposal_sent → proposal_accepted (→ case_completed). */
export interface FunnelEvent {
  id: string;
  userId?: string;
  name: string;
  caseId?: string;
  properties?: Record<string, string | number | boolean>;
  createdAt: string;
}

export interface ConsentRecord {
  id: string;
  userId: string;
  tosVersion: string;
  privacyVersion: string;
  consentedAt: string;
  ipAddress?: string;
}

export interface DataDeletionRequest {
  id: string;
  userId: string;
  status: 'requested' | 'in_progress' | 'completed' | 'cancelled';
  requestedAt: string;
  completedAt?: string;
}
