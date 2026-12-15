-- CaseLoop Row Level Security policies (docs/ARCHITECTURE-MVP.md §4).
--
-- "Privilege isolation belongs in the database, not in handler code."
-- An unauthorized cross-party read is a legal injury, not a bug.
--
-- Model:
--   The application connects as the NON-OWNER role `caseloop_app`. Migrations
--   run as the owner role (`caseloop`), which bypasses RLS by ownership.
--   Per request/transaction the API sets:
--       SET LOCAL app.user_id  = '<uuid>'   (or '' for anonymous)
--       SET LOCAL app.user_role = 'client' | 'lawyer' | 'admin' | 'service'
--   `service` is an elevated server context (signup, engagement acceptance,
--   notification fan-out) that is admin-equivalent at the policy level but is
--   only ever set inside server code, never from a request payload.
--
-- `case_members` is the single authorization source for case access.
-- app.is_case_member() is SECURITY DEFINER so it can be referenced from
-- policies on case_members itself without recursive policy evaluation.
--
-- This file is idempotent and re-runnable.

BEGIN;

CREATE SCHEMA IF NOT EXISTS app;

-- ── Context helpers ─────────────────────────────────────────────────────────

CREATE OR REPLACE FUNCTION app.current_user_id() RETURNS uuid
LANGUAGE sql STABLE SET search_path = public AS $$
  SELECT nullif(current_setting('app.user_id', true), '')::uuid
$$;

CREATE OR REPLACE FUNCTION app.current_user_role() RETURNS text
LANGUAGE sql STABLE SET search_path = public AS $$
  SELECT coalesce(nullif(current_setting('app.user_role', true), ''), 'anon')
$$;

-- 'service' is the server's elevated context; treat it as admin-equivalent.
CREATE OR REPLACE FUNCTION app.is_admin() RETURNS boolean
LANGUAGE sql STABLE SET search_path = public AS $$
  SELECT app.current_user_role() IN ('admin', 'service')
$$;

CREATE OR REPLACE FUNCTION app.is_case_member(target_case_id uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT EXISTS (
    SELECT 1 FROM case_members cm
    WHERE cm.case_id = target_case_id AND cm.user_id = app.current_user_id()
  )
$$;

-- ── users ───────────────────────────────────────────────────────────────────

ALTER TABLE users ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS users_select ON users;
CREATE POLICY users_select ON users FOR SELECT
  USING (app.is_admin() OR id = app.current_user_id());

DROP POLICY IF EXISTS users_insert ON users;
CREATE POLICY users_insert ON users FOR INSERT
  WITH CHECK (app.is_admin() OR id = app.current_user_id());

DROP POLICY IF EXISTS users_update ON users;
CREATE POLICY users_update ON users FOR UPDATE
  USING (app.is_admin() OR id = app.current_user_id())
  WITH CHECK (app.is_admin() OR id = app.current_user_id());

-- No delete policy: users are deactivated (is_active), never deleted ad hoc.
-- DPDP erasure runs through the data_deletion_requests cascade, under service.

-- ── accounts (auth identities) ──────────────────────────────────────────────

ALTER TABLE accounts ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS accounts_select ON accounts;
CREATE POLICY accounts_select ON accounts FOR SELECT
  USING (app.is_admin() OR user_id = app.current_user_id());

DROP POLICY IF EXISTS accounts_insert ON accounts;
CREATE POLICY accounts_insert ON accounts FOR INSERT
  WITH CHECK (app.is_admin() OR user_id = app.current_user_id());

DROP POLICY IF EXISTS accounts_update ON accounts;
CREATE POLICY accounts_update ON accounts FOR UPDATE
  USING (app.is_admin() OR user_id = app.current_user_id())
  WITH CHECK (app.is_admin() OR user_id = app.current_user_id());

DROP POLICY IF EXISTS accounts_delete ON accounts;
CREATE POLICY accounts_delete ON accounts FOR DELETE
  USING (app.is_admin() OR user_id = app.current_user_id());

-- ── sessions ────────────────────────────────────────────────────────────────

ALTER TABLE sessions ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS sessions_select ON sessions;
CREATE POLICY sessions_select ON sessions FOR SELECT
  USING (app.is_admin() OR user_id = app.current_user_id());

DROP POLICY IF EXISTS sessions_insert ON sessions;
CREATE POLICY sessions_insert ON sessions FOR INSERT
  WITH CHECK (app.is_admin() OR user_id = app.current_user_id());

DROP POLICY IF EXISTS sessions_update ON sessions;
CREATE POLICY sessions_update ON sessions FOR UPDATE
  USING (app.is_admin() OR user_id = app.current_user_id())
  WITH CHECK (app.is_admin() OR user_id = app.current_user_id());

DROP POLICY IF EXISTS sessions_delete ON sessions;
CREATE POLICY sessions_delete ON sessions FOR DELETE
  USING (app.is_admin() OR user_id = app.current_user_id());

-- Secrets belong to the identity service, including when a product admin signs in.
ALTER TABLE two_factors ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS two_factors_identity ON two_factors;
CREATE POLICY two_factors_identity ON two_factors FOR ALL
  USING (app.current_user_role() = 'service')
  WITH CHECK (app.current_user_role() = 'service');

-- ── verifications (email verify / reset tokens): service context only ───────

ALTER TABLE verifications ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS verifications_select ON verifications;
CREATE POLICY verifications_select ON verifications FOR SELECT USING (app.is_admin());

DROP POLICY IF EXISTS verifications_insert ON verifications;
CREATE POLICY verifications_insert ON verifications FOR INSERT WITH CHECK (app.is_admin());

DROP POLICY IF EXISTS verifications_update ON verifications;
CREATE POLICY verifications_update ON verifications FOR UPDATE
  USING (app.is_admin()) WITH CHECK (app.is_admin());

DROP POLICY IF EXISTS verifications_delete ON verifications;
CREATE POLICY verifications_delete ON verifications FOR DELETE USING (app.is_admin());

-- ── lawyer_profiles ─────────────────────────────────────────────────────────

ALTER TABLE lawyer_profiles ENABLE ROW LEVEL SECURITY;

-- Self, admin, and the advocate directory: MVP discovery exposes VERIFIED
-- profiles only (specialisation + city filtered list).
DROP POLICY IF EXISTS lawyer_profiles_select ON lawyer_profiles;
CREATE POLICY lawyer_profiles_select ON lawyer_profiles FOR SELECT
  USING (
    app.is_admin()
    OR user_id = app.current_user_id()
    OR verification_status = 'verified'
  );

DROP POLICY IF EXISTS lawyer_profiles_insert ON lawyer_profiles;
CREATE POLICY lawyer_profiles_insert ON lawyer_profiles FOR INSERT
  WITH CHECK (app.is_admin() OR user_id = app.current_user_id());

DROP POLICY IF EXISTS lawyer_profiles_update ON lawyer_profiles;
CREATE POLICY lawyer_profiles_update ON lawyer_profiles FOR UPDATE
  USING (app.is_admin() OR user_id = app.current_user_id())
  WITH CHECK (app.is_admin() OR user_id = app.current_user_id());

DROP POLICY IF EXISTS lawyer_profiles_delete ON lawyer_profiles;
CREATE POLICY lawyer_profiles_delete ON lawyer_profiles FOR DELETE USING (app.is_admin());

-- ── organisations: reserved, deny all to the app role ───────────────────────

ALTER TABLE organisations ENABLE ROW LEVEL SECURITY;
-- No policies = no app-role access. Wired up in the multi-seat phase.

-- ── cases ───────────────────────────────────────────────────────────────────

ALTER TABLE cases ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS cases_select ON cases;
CREATE POLICY cases_select ON cases FOR SELECT
  USING (app.is_admin() OR app.is_case_member(id));

DROP POLICY IF EXISTS cases_insert ON cases;
CREATE POLICY cases_insert ON cases FOR INSERT
  WITH CHECK (app.is_admin() OR client_id = app.current_user_id());

DROP POLICY IF EXISTS cases_update ON cases;
CREATE POLICY cases_update ON cases FOR UPDATE
  USING (app.is_admin() OR client_id = app.current_user_id() OR app.is_case_member(id))
  WITH CHECK (app.is_admin() OR client_id = app.current_user_id() OR app.is_case_member(id));

DROP POLICY IF EXISTS cases_delete ON cases;
CREATE POLICY cases_delete ON cases FOR DELETE USING (app.is_admin());

-- ── case_members: the single authorization source ───────────────────────────

ALTER TABLE case_members ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS case_members_select ON case_members;
CREATE POLICY case_members_select ON case_members FOR SELECT
  USING (
    app.is_admin()
    OR user_id = app.current_user_id()
    OR app.is_case_member(case_id)
  );

-- Membership is granted only by the server's elevated context (client added on
-- case creation; advocate added on proposal acceptance). Never user-writable.
DROP POLICY IF EXISTS case_members_insert ON case_members;
CREATE POLICY case_members_insert ON case_members FOR INSERT
  WITH CHECK (app.is_admin());

DROP POLICY IF EXISTS case_members_update ON case_members;
CREATE POLICY case_members_update ON case_members FOR UPDATE
  USING (app.is_admin()) WITH CHECK (app.is_admin());

DROP POLICY IF EXISTS case_members_delete ON case_members;
CREATE POLICY case_members_delete ON case_members FOR DELETE USING (app.is_admin());

-- ── documents ───────────────────────────────────────────────────────────────

ALTER TABLE documents ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS documents_select ON documents;
CREATE POLICY documents_select ON documents FOR SELECT
  USING (app.is_admin() OR app.is_case_member(case_id));

DROP POLICY IF EXISTS documents_insert ON documents;
CREATE POLICY documents_insert ON documents FOR INSERT
  WITH CHECK (
    app.is_admin()
    OR (app.is_case_member(case_id) AND uploaded_by = app.current_user_id())
  );

DROP POLICY IF EXISTS documents_update ON documents;
CREATE POLICY documents_update ON documents FOR UPDATE
  USING (
    app.is_admin()
    OR (app.is_case_member(case_id) AND uploaded_by = app.current_user_id())
  )
  WITH CHECK (
    app.is_admin()
    OR (app.is_case_member(case_id) AND uploaded_by = app.current_user_id())
  );

DROP POLICY IF EXISTS documents_delete ON documents;
CREATE POLICY documents_delete ON documents FOR DELETE
  USING (app.is_admin() OR uploaded_by = app.current_user_id());

-- ── timeline_events: append-only ────────────────────────────────────────────

ALTER TABLE timeline_events ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS timeline_events_select ON timeline_events;
CREATE POLICY timeline_events_select ON timeline_events FOR SELECT
  USING (app.is_admin() OR app.is_case_member(case_id));

DROP POLICY IF EXISTS timeline_events_insert ON timeline_events;
CREATE POLICY timeline_events_insert ON timeline_events FOR INSERT
  WITH CHECK (
    app.is_admin()
    OR (
      app.is_case_member(case_id)
      AND (actor_user_id = app.current_user_id() OR actor_user_id IS NULL)
    )
  );

-- No update/delete policies: the timeline is immutable.

-- ── audit_logs: admin-readable, service-written ─────────────────────────────

ALTER TABLE audit_logs ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS audit_logs_select ON audit_logs;
CREATE POLICY audit_logs_select ON audit_logs FOR SELECT USING (app.is_admin());

DROP POLICY IF EXISTS audit_logs_insert ON audit_logs;
CREATE POLICY audit_logs_insert ON audit_logs FOR INSERT
  WITH CHECK (app.is_admin() OR actor_user_id = app.current_user_id());

-- ── consent_records ─────────────────────────────────────────────────────────

ALTER TABLE consent_records ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS consent_records_select ON consent_records;
CREATE POLICY consent_records_select ON consent_records FOR SELECT
  USING (app.is_admin() OR user_id = app.current_user_id());

DROP POLICY IF EXISTS consent_records_insert ON consent_records;
CREATE POLICY consent_records_insert ON consent_records FOR INSERT
  WITH CHECK (app.is_admin() OR user_id = app.current_user_id());

-- Immutable once written; only service/admin may correct.
DROP POLICY IF EXISTS consent_records_update ON consent_records;
CREATE POLICY consent_records_update ON consent_records FOR UPDATE
  USING (app.is_admin()) WITH CHECK (app.is_admin());

-- ── data_deletion_requests ──────────────────────────────────────────────────

ALTER TABLE data_deletion_requests ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS data_deletion_requests_select ON data_deletion_requests;
CREATE POLICY data_deletion_requests_select ON data_deletion_requests FOR SELECT
  USING (app.is_admin() OR user_id = app.current_user_id());

DROP POLICY IF EXISTS data_deletion_requests_insert ON data_deletion_requests;
CREATE POLICY data_deletion_requests_insert ON data_deletion_requests FOR INSERT
  WITH CHECK (app.is_admin() OR user_id = app.current_user_id());

DROP POLICY IF EXISTS data_deletion_requests_update ON data_deletion_requests;
CREATE POLICY data_deletion_requests_update ON data_deletion_requests FOR UPDATE
  USING (app.is_admin()) WITH CHECK (app.is_admin());

-- ── case_external_refs ──────────────────────────────────────────────────────

ALTER TABLE case_external_refs ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS case_external_refs_select ON case_external_refs;
CREATE POLICY case_external_refs_select ON case_external_refs FOR SELECT
  USING (app.is_admin() OR app.is_case_member(case_id));

DROP POLICY IF EXISTS case_external_refs_insert ON case_external_refs;
CREATE POLICY case_external_refs_insert ON case_external_refs FOR INSERT
  WITH CHECK (
    app.is_admin()
    OR (app.is_case_member(case_id) AND created_by = app.current_user_id())
  );

DROP POLICY IF EXISTS case_external_refs_delete ON case_external_refs;
CREATE POLICY case_external_refs_delete ON case_external_refs FOR DELETE USING (app.is_admin());

-- ── events (funnel): admin-readable, any-authenticated/service-writable ─────

ALTER TABLE events ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS events_select ON events;
CREATE POLICY events_select ON events FOR SELECT USING (app.is_admin());

DROP POLICY IF EXISTS events_insert ON events;
CREATE POLICY events_insert ON events FOR INSERT
  WITH CHECK (app.is_admin() OR user_id = app.current_user_id());

-- Bootstrap only the posting client. Further membership changes go through
-- the ordinary restricted policies.
CREATE OR REPLACE FUNCTION app.add_posting_client() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
  INSERT INTO public.case_members (case_id, user_id, member_role)
    VALUES (NEW.id, NEW.client_id, 'client');
  RETURN NEW;
END
$$;
DROP TRIGGER IF EXISTS add_posting_client ON cases;
CREATE TRIGGER add_posting_client AFTER INSERT ON cases
  FOR EACH ROW WHEN (NEW.client_id = app.current_user_id() AND app.current_user_role() = 'client')
  EXECUTE FUNCTION app.add_posting_client();

CREATE SEQUENCE IF NOT EXISTS app.case_reference_number;
GRANT USAGE ON SEQUENCE app.case_reference_number TO caseloop_app;

-- Directory readers need the advocate's display name without access to
-- private user rows, verification notes or proof document keys.
CREATE OR REPLACE VIEW app.verified_advocates WITH (security_barrier = true) AS
SELECT u.id, u.name, p.specialisations, p.cities, p.languages, p.experience,
       p.bio, p.qualifications, p.bar_council, p.availability
FROM public.users u JOIN public.lawyer_profiles p ON p.user_id = u.id
WHERE u.is_active AND u.email_verified AND u.role = 'lawyer'
  AND p.verification_status = 'verified' AND app.current_user_id() IS NOT NULL;
GRANT SELECT ON app.verified_advocates TO caseloop_app;

-- ── Direct requests ─────────────────────────────────────────────────────────
-- Matters are never listed publicly. A client asks specific advocates, and
-- only those advocates may read the matter before one of them is engaged.

CREATE OR REPLACE FUNCTION app.is_case_client(target_case_id uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT EXISTS (
    SELECT 1 FROM case_members cm
    WHERE cm.case_id = target_case_id AND cm.user_id = app.current_user_id() AND cm.member_role = 'client'
  )
$$;

DO $status$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'engagement_request_status_check') THEN
    ALTER TABLE engagement_requests ADD CONSTRAINT engagement_request_status_check
      CHECK (status IN ('requested', 'declined', 'withdrawn', 'closed'));
  END IF;
END
$status$;

ALTER TABLE engagement_requests ENABLE ROW LEVEL SECURITY;

-- The client sees every request on their matter; an advocate sees only their own.
-- An engaged advocate does not learn which colleagues were also asked.
DROP POLICY IF EXISTS request_read ON engagement_requests;
CREATE POLICY request_read ON engagement_requests FOR SELECT
  USING (lawyer_id = app.current_user_id() OR app.is_case_client(case_id));

DROP POLICY IF EXISTS request_send ON engagement_requests;
CREATE POLICY request_send ON engagement_requests FOR INSERT WITH CHECK (
  app.is_case_client(case_id) AND status = 'requested'
  AND lawyer_id IN (SELECT id FROM app.verified_advocates)
);

-- Each party has exactly one move: the advocate declines, the client withdraws.
DROP POLICY IF EXISTS request_decline ON engagement_requests;
CREATE POLICY request_decline ON engagement_requests FOR UPDATE
  USING (lawyer_id = app.current_user_id() AND status = 'requested')
  WITH CHECK (lawyer_id = app.current_user_id() AND status = 'declined');

DROP POLICY IF EXISTS request_withdraw ON engagement_requests;
CREATE POLICY request_withdraw ON engagement_requests FOR UPDATE
  USING (app.is_case_client(case_id) AND status = 'requested')
  WITH CHECK (app.is_case_client(case_id) AND status = 'withdrawn');

-- How busy each verified advocate is, as bare counts. Ranking needs this,
-- but no reader may learn which matters an advocate is working on.
CREATE OR REPLACE FUNCTION app.advocate_caseloads()
RETURNS TABLE (lawyer_id uuid, active_cases int, waiting_requests int)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
  SELECT a.id,
    (SELECT count(*) FROM public.case_members m JOIN public.cases c ON c.id = m.case_id
      WHERE m.user_id = a.id AND m.member_role = 'advocate' AND c.status IN ('engaged', 'active'))::int,
    (SELECT count(*) FROM public.engagement_requests r
      WHERE r.lawyer_id = a.id AND r.status = 'requested' AND r.expires_at > now()
        AND NOT EXISTS (SELECT 1 FROM public.proposals p WHERE p.case_id = r.case_id AND p.lawyer_id = r.lawyer_id))::int
  FROM app.verified_advocates a
$$;

-- An advocate's inbox. The description and client reference are readable only
-- while the request is live: once it lapses, is declined, withdrawn or closed,
-- the advocate keeps the headline but loses the privileged details.
-- The client's name stays visible so the advocate can run a conflict check.
CREATE OR REPLACE VIEW app.requested_matters WITH (security_barrier = true) AS
SELECT r.id AS request_id, r.case_id, c.ref_id, c.title, c.category, c.city, c.assistance_type, c.urgency,
       CASE WHEN live.is_live THEN c.description END AS description,
       CASE WHEN live.is_live THEN c.existing_case_number END AS existing_case_number,
       u.name AS client_name, r.note, r.status, r.decline_reason, r.created_at, r.expires_at, r.responded_at,
       p.id AS proposal_id, p.status AS proposal_status, c.status AS case_status, live.is_live
FROM public.engagement_requests r
JOIN public.cases c ON c.id = r.case_id
JOIN public.users u ON u.id = c.client_id
LEFT JOIN public.proposals p ON p.case_id = r.case_id AND p.lawyer_id = r.lawyer_id
-- Live means: still choosing (or this advocate was hired), and either terms are
-- awaiting the client's decision or the request has not lapsed unanswered.
CROSS JOIN LATERAL (SELECT r.status = 'requested' AND (
  p.status = 'accepted'
  OR (c.status IN ('open', 'in_review')
      AND (p.status = 'submitted' OR (p.id IS NULL AND r.expires_at > now())))
) AS is_live) live
WHERE r.lawyer_id = app.current_user_id()
  AND EXISTS (SELECT 1 FROM app.verified_advocates WHERE id = app.current_user_id());
GRANT SELECT ON app.requested_matters TO caseloop_app;

-- The client hears about a decline through the matter's own activity feed.
CREATE OR REPLACE FUNCTION app.record_request_decline() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
  INSERT INTO public.timeline_events(case_id, category, title, actor_user_id)
  VALUES (NEW.case_id, 'request_declined', 'An advocate declined the request', NEW.lawyer_id);
  INSERT INTO public.audit_logs(entity_id, entity_type, action, actor_user_id)
  VALUES (NEW.id::text, 'engagement_request', 'request_declined', NEW.lawyer_id);
  INSERT INTO public.events(case_id, user_id, name) VALUES (NEW.case_id, NEW.lawyer_id, 'request_declined');
  UPDATE public.cases SET last_activity_at = now() WHERE id = NEW.case_id;
  RETURN NEW;
END
$$;
DROP TRIGGER IF EXISTS record_request_decline ON engagement_requests;
CREATE TRIGGER record_request_decline AFTER UPDATE OF status ON engagement_requests FOR EACH ROW
WHEN (NEW.status = 'declined' AND OLD.status IS DISTINCT FROM NEW.status)
EXECUTE FUNCTION app.record_request_decline();

ALTER TABLE proposals ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS proposal_read ON proposals;
CREATE POLICY proposal_read ON proposals FOR SELECT USING (
  lawyer_id=app.current_user_id() OR EXISTS (SELECT 1 FROM case_members
    WHERE case_id=proposals.case_id AND user_id=app.current_user_id() AND member_role='client')
);
DROP POLICY IF EXISTS proposal_submit ON proposals;
-- Only an advocate the client asked, on a live request, may send terms.
CREATE POLICY proposal_submit ON proposals FOR INSERT WITH CHECK (
  lawyer_id=app.current_user_id() AND status='submitted'
  AND EXISTS (SELECT 1 FROM app.verified_advocates WHERE id=app.current_user_id())
  AND EXISTS (SELECT 1 FROM engagement_requests r WHERE r.case_id=proposals.case_id
              AND r.lawyer_id=app.current_user_id() AND r.status='requested' AND r.expires_at>now())
);
-- Retired with the public job board; matters now reach advocates only by request.
DROP VIEW IF EXISTS app.open_jobs;
DROP POLICY IF EXISTS proposal_decide ON proposals;
CREATE POLICY proposal_decide ON proposals FOR UPDATE USING (
  EXISTS (SELECT 1 FROM case_members WHERE case_id=proposals.case_id
          AND user_id=app.current_user_id() AND member_role='client')
);

-- The proposing advocate has no membership yet. Limit this elevated write to
-- the single job being proposed on, and serialize submissions with acceptance.
CREATE OR REPLACE FUNCTION app.record_proposal() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
  UPDATE public.cases SET status='in_review',last_activity_at=now(),updated_at=now()
  WHERE id=NEW.case_id AND status IN ('open','in_review');
  IF NOT FOUND THEN RAISE EXCEPTION 'Job no longer open' USING ERRCODE='23514'; END IF;
  INSERT INTO public.timeline_events(case_id,category,title,actor_user_id)
  VALUES(NEW.case_id,'proposal_sent','Proposal received',NEW.lawyer_id);
  INSERT INTO public.audit_logs(entity_id,entity_type,action,actor_user_id)
  VALUES(NEW.id::text,'proposal','proposal_sent',NEW.lawyer_id);
  INSERT INTO public.events(case_id,user_id,name) VALUES(NEW.case_id,NEW.lawyer_id,'proposal_sent');
  RETURN NEW;
END
$$;
DROP TRIGGER IF EXISTS record_proposal ON proposals;
CREATE TRIGGER record_proposal AFTER INSERT ON proposals FOR EACH ROW EXECUTE FUNCTION app.record_proposal();

CREATE OR REPLACE FUNCTION app.engage_advocate() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
  IF OLD.status <> 'submitted' THEN RAISE EXCEPTION 'Proposal already decided' USING ERRCODE='23514'; END IF;
  UPDATE public.cases SET status='engaged',lawyer_id=NEW.lawyer_id,last_activity_at=now(),updated_at=now()
  WHERE id=NEW.case_id AND status='in_review';
  IF NOT FOUND THEN RAISE EXCEPTION 'Job no longer open' USING ERRCODE='23514'; END IF;
  INSERT INTO public.case_members(case_id,user_id,member_role)
  VALUES(NEW.case_id,NEW.lawyer_id,'advocate');
  -- The other advocates asked lose access to the matter's details at once.
  UPDATE public.engagement_requests SET status='closed',responded_at=coalesce(responded_at,now())
  WHERE case_id=NEW.case_id AND lawyer_id<>NEW.lawyer_id AND status='requested';
  RETURN NEW;
END
$$;
DROP TRIGGER IF EXISTS engage_advocate ON proposals;
CREATE TRIGGER engage_advocate AFTER UPDATE OF status ON proposals FOR EACH ROW
WHEN (NEW.status='accepted' AND OLD.status IS DISTINCT FROM NEW.status)
EXECUTE FUNCTION app.engage_advocate();

ALTER TABLE messages ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS message_read ON messages;
CREATE POLICY message_read ON messages FOR SELECT USING(app.is_case_member(case_id));
DROP POLICY IF EXISTS message_send ON messages;
CREATE POLICY message_send ON messages FOR INSERT WITH CHECK (
  app.is_case_member(case_id) AND sender_id=app.current_user_id()
);
ALTER TABLE calendar_entries ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS calendar_read ON calendar_entries;
CREATE POLICY calendar_read ON calendar_entries FOR SELECT USING(app.is_case_member(case_id));
DROP POLICY IF EXISTS calendar_create ON calendar_entries;
CREATE POLICY calendar_create ON calendar_entries FOR INSERT WITH CHECK (
  app.is_case_member(case_id) AND created_by=app.current_user_id() AND
  (assigned_to IS NULL OR EXISTS (SELECT 1 FROM case_members WHERE case_id=calendar_entries.case_id AND user_id=assigned_to))
);
DROP POLICY IF EXISTS calendar_update ON calendar_entries;
CREATE POLICY calendar_update ON calendar_entries FOR UPDATE USING(app.is_case_member(case_id));

ALTER TABLE message_reads ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS own_reads ON message_reads;
CREATE POLICY own_reads ON message_reads FOR SELECT USING(reader_id=app.current_user_id()
  AND EXISTS(SELECT 1 FROM messages WHERE id=message_id));
DROP POLICY IF EXISTS record_read ON message_reads;
CREATE POLICY record_read ON message_reads FOR INSERT WITH CHECK(reader_id=app.current_user_id()
  AND EXISTS(SELECT 1 FROM messages WHERE id=message_id));

DROP POLICY IF EXISTS reminder_worker_read ON calendar_entries;
CREATE POLICY reminder_worker_read ON calendar_entries FOR SELECT USING(app.current_user_role()='service');
ALTER TABLE hearing_reminders ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS reminder_worker ON hearing_reminders;
CREATE POLICY reminder_worker ON hearing_reminders FOR ALL USING(app.current_user_role()='service')
  WITH CHECK(app.current_user_role()='service');
DROP POLICY IF EXISTS reminder_recipient ON hearing_reminders;
CREATE POLICY reminder_recipient ON hearing_reminders FOR SELECT USING(recipient_id=app.current_user_id()
  AND EXISTS(SELECT 1 FROM calendar_entries WHERE id=entry_id));

COMMIT;
