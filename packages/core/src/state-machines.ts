// Owned state machines (docs/ARCHITECTURE-MVP.md §4).
//
// Every status transition in the product must go through `assertTransition` —
// status columns stay private to repository methods, and every accepted
// transition writes an audit row + emits a domain event in the same
// transaction (outbox pattern, wired at the API layer).
//
// These maps are the single source of truth. The web app mirrors them for UX
// only; enforcement is server-side.

import type {
  CaseStatus,
  EngagementStatus,
  ProposalStatus,
  VerificationStatus,
} from './types.js';

export type TransitionError = {
  readonly from: string;
  readonly to: string;
  readonly machine: string;
};

export class InvalidTransitionError extends Error {
  readonly from: string;
  readonly to: string;
  readonly machine: string;

  constructor(error: TransitionError) {
    super(
      `Invalid ${error.machine} transition: ${error.from} → ${error.to}`,
    );
    this.name = 'InvalidTransitionError';
    this.from = error.from;
    this.to = error.to;
    this.machine = error.machine;
  }
}

// case: draft → open → in_review → engaged → active → closed
//                                    ↘ on_hold ↗      ↘ cancelled
export const CASE_TRANSITIONS: Readonly<Record<CaseStatus, readonly CaseStatus[]>> = {
  draft: ['open', 'cancelled'],
  open: ['in_review', 'cancelled'],
  in_review: ['engaged', 'cancelled'],
  engaged: ['active', 'on_hold', 'cancelled'],
  on_hold: ['active', 'cancelled'],
  active: ['closed', 'on_hold', 'cancelled'],
  closed: [],
  cancelled: [],
};

// engagement: requested → proposal_sent → accepted → completed | declined | withdrawn
export const ENGAGEMENT_TRANSITIONS: Readonly<
  Record<EngagementStatus, readonly EngagementStatus[]>
> = {
  requested: ['proposal_sent', 'declined', 'withdrawn'],
  proposal_sent: ['accepted', 'declined', 'withdrawn'],
  accepted: ['completed', 'withdrawn'],
  completed: [],
  declined: [],
  withdrawn: [],
};

// proposal: draft → submitted → accepted | declined | withdrawn | expired
export const PROPOSAL_TRANSITIONS: Readonly<
  Record<ProposalStatus, readonly ProposalStatus[]>
> = {
  draft: ['submitted', 'withdrawn'],
  submitted: ['accepted', 'declined', 'withdrawn', 'expired'],
  accepted: [],
  declined: [],
  withdrawn: [],
  expired: [],
};

// verification: unverified → pending → verified | rejected
export const VERIFICATION_TRANSITIONS: Readonly<
  Record<VerificationStatus, readonly VerificationStatus[]>
> = {
  unverified: ['pending'],
  pending: ['verified', 'rejected'],
  verified: [],
  rejected: ['pending'],
};

export function canTransition(
  machine: Readonly<Record<string, readonly string[]>>,
  from: string,
  to: string,
): boolean {
  if (from === to) return false;
  return machine[from]?.includes(to) ?? false;
}

/** Throws `InvalidTransitionError` on an illegal move. Repositories call this
 *  inside the same transaction that writes the audit row and the outbox event. */
export function assertTransition(
  machine: Readonly<Record<string, readonly string[]>>,
  machineName: string,
  from: string,
  to: string,
): void {
  if (!canTransition(machine, from, to)) {
    throw new InvalidTransitionError({ machine: machineName, from, to });
  }
}
