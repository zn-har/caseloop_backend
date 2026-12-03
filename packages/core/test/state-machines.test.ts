// Unit tests for the owned state machines (packages/core/src/state-machines.ts).
// Runner: node:test via tsx (no native deps — see apps/api/test for rationale).

import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
  CASE_TRANSITIONS,
  ENGAGEMENT_TRANSITIONS,
  PROPOSAL_TRANSITIONS,
  VERIFICATION_TRANSITIONS,
  assertTransition,
  canTransition,
  InvalidTransitionError,
} from '../src/index.js';

describe('case state machine', () => {
  it('follows the doc’s spine: draft → open → in_review → engaged → active → closed', () => {
    assertTransition(CASE_TRANSITIONS, 'case', 'draft', 'open');
    assertTransition(CASE_TRANSITIONS, 'case', 'open', 'in_review');
    assertTransition(CASE_TRANSITIONS, 'case', 'in_review', 'engaged');
    assertTransition(CASE_TRANSITIONS, 'case', 'engaged', 'active');
    assertTransition(CASE_TRANSITIONS, 'case', 'active', 'closed');
  });

  it('allows engaged ⇄ on_hold', () => {
    assert.ok(canTransition(CASE_TRANSITIONS, 'engaged', 'on_hold'));
    assert.ok(canTransition(CASE_TRANSITIONS, 'on_hold', 'active'));
  });

  it('rejects skips and reversals', () => {
    assert.throws(
      () => assertTransition(CASE_TRANSITIONS, 'case', 'draft', 'engaged'),
      InvalidTransitionError,
    );
    assert.throws(
      () => assertTransition(CASE_TRANSITIONS, 'case', 'closed', 'open'),
      InvalidTransitionError,
    );
    assert.throws(
      () => assertTransition(CASE_TRANSITIONS, 'case', 'cancelled', 'open'),
      InvalidTransitionError,
    );
  });

  it('closed and cancelled are terminal', () => {
    assert.deepEqual(CASE_TRANSITIONS.closed, []);
    assert.deepEqual(CASE_TRANSITIONS.cancelled, []);
  });
});

describe('engagement state machine', () => {
  it('requested → proposal_sent → accepted → completed', () => {
    assertTransition(ENGAGEMENT_TRANSITIONS, 'engagement', 'requested', 'proposal_sent');
    assertTransition(ENGAGEMENT_TRANSITIONS, 'engagement', 'proposal_sent', 'accepted');
    assertTransition(ENGAGEMENT_TRANSITIONS, 'engagement', 'accepted', 'completed');
  });

  it('declines and withdrawals branch from pre-acceptance states only', () => {
    assert.ok(canTransition(ENGAGEMENT_TRANSITIONS, 'requested', 'declined'));
    assert.ok(canTransition(ENGAGEMENT_TRANSITIONS, 'accepted', 'withdrawn'));
    assert.ok(!canTransition(ENGAGEMENT_TRANSITIONS, 'completed', 'withdrawn'));
    assert.ok(!canTransition(ENGAGEMENT_TRANSITIONS, 'declined', 'accepted'));
  });
});

describe('proposal state machine', () => {
  it('draft → submitted → accepted, with expiry and withdrawal', () => {
    assertTransition(PROPOSAL_TRANSITIONS, 'proposal', 'draft', 'submitted');
    assertTransition(PROPOSAL_TRANSITIONS, 'proposal', 'submitted', 'accepted');
    assertTransition(PROPOSAL_TRANSITIONS, 'proposal', 'submitted', 'expired');
    assertTransition(PROPOSAL_TRANSITIONS, 'proposal', 'draft', 'withdrawn');
    assert.ok(!canTransition(PROPOSAL_TRANSITIONS, 'draft', 'accepted'));
  });
});

describe('verification state machine', () => {
  it('unverified → pending → verified | rejected, rejected → pending resubmission', () => {
    assertTransition(VERIFICATION_TRANSITIONS, 'verification', 'unverified', 'pending');
    assertTransition(VERIFICATION_TRANSITIONS, 'verification', 'pending', 'verified');
    assertTransition(VERIFICATION_TRANSITIONS, 'verification', 'pending', 'rejected');
    assertTransition(VERIFICATION_TRANSITIONS, 'verification', 'rejected', 'pending');
    assert.ok(!canTransition(VERIFICATION_TRANSITIONS, 'unverified', 'verified'));
  });
});
