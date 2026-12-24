-- The whole schema as of Drizzle migrations 0000-0008, squashed. Never edit it:
-- later changes are new files in this folder.
-- Row-level security is not here. It lives in ../../policies.sql, applied after every upgrade.

CREATE TYPE public.case_status AS ENUM (
    'draft',
    'open',
    'in_review',
    'engaged',
    'active',
    'on_hold',
    'closed',
    'cancelled'
);

CREATE TYPE public.case_urgency AS ENUM (
    'low',
    'medium',
    'high',
    'critical'
);

CREATE TYPE public.deletion_request_status AS ENUM (
    'requested',
    'in_progress',
    'completed',
    'cancelled'
);

CREATE TYPE public.external_ref_kind AS ENUM (
    'cnr',
    'case_number',
    'other'
);

CREATE TYPE public.lawyer_availability AS ENUM (
    'available',
    'busy',
    'unavailable'
);

CREATE TYPE public.member_role AS ENUM (
    'client',
    'advocate',
    'observer'
);

CREATE TYPE public.timeline_event_type AS ENUM (
    'system',
    'user'
);

CREATE TYPE public.user_role AS ENUM (
    'client',
    'lawyer',
    'admin'
);

CREATE TYPE public.verification_status AS ENUM (
    'unverified',
    'pending',
    'verified',
    'rejected'
);

CREATE TABLE public.accounts (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    provider text NOT NULL,
    provider_account_id text NOT NULL,
    password_hash text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);

CREATE TABLE public.audit_logs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    actor_user_id uuid,
    action text NOT NULL,
    entity_type text NOT NULL,
    entity_id text NOT NULL,
    details jsonb,
    ip_address text,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

CREATE TABLE public.calendar_entries (
    id uuid NOT NULL,
    case_id uuid NOT NULL,
    kind text NOT NULL,
    title text NOT NULL,
    due_at timestamp with time zone NOT NULL,
    assigned_to uuid,
    completed boolean DEFAULT false NOT NULL,
    created_by uuid NOT NULL
);

CREATE TABLE public.case_external_refs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    case_id uuid NOT NULL,
    kind public.external_ref_kind NOT NULL,
    value text NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

CREATE TABLE public.case_members (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    case_id uuid NOT NULL,
    user_id uuid NOT NULL,
    member_role public.member_role NOT NULL,
    invited_by uuid,
    joined_at timestamp with time zone DEFAULT now() NOT NULL
);

CREATE TABLE public.cases (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    ref_id text NOT NULL,
    title text NOT NULL,
    category text NOT NULL,
    city text NOT NULL,
    assistance_type text NOT NULL,
    urgency public.case_urgency DEFAULT 'medium'::public.case_urgency NOT NULL,
    description text NOT NULL,
    existing_case_number text,
    status public.case_status DEFAULT 'draft'::public.case_status NOT NULL,
    client_id uuid NOT NULL,
    lawyer_id uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    last_activity_at timestamp with time zone DEFAULT now() NOT NULL
);

CREATE TABLE public.consent_records (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    tos_version text NOT NULL,
    privacy_version text NOT NULL,
    ip_address text,
    consented_at timestamp with time zone DEFAULT now() NOT NULL
);

CREATE TABLE public.data_deletion_requests (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    status public.deletion_request_status DEFAULT 'requested'::public.deletion_request_status NOT NULL,
    requested_at timestamp with time zone DEFAULT now() NOT NULL,
    completed_at timestamp with time zone
);

CREATE TABLE public.documents (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    case_id uuid NOT NULL,
    name text NOT NULL,
    category text NOT NULL,
    mime_type text,
    size bigint NOT NULL,
    storage_key text NOT NULL,
    uploaded_by uuid NOT NULL,
    description text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    uploaded boolean DEFAULT true NOT NULL
);

CREATE TABLE public.engagement_requests (
    id uuid NOT NULL,
    case_id uuid NOT NULL,
    lawyer_id uuid NOT NULL,
    note text,
    status text DEFAULT 'requested'::text NOT NULL,
    decline_reason text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    responded_at timestamp with time zone
);

CREATE TABLE public.events (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid,
    name text NOT NULL,
    case_id uuid,
    properties jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

CREATE TABLE public.hearing_reminders (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    entry_id uuid NOT NULL,
    recipient_id uuid NOT NULL,
    email_sent_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

CREATE TABLE public.lawyer_profiles (
    user_id uuid NOT NULL,
    bar_registration text NOT NULL,
    bar_council text NOT NULL,
    specialisations text[] NOT NULL,
    experience integer DEFAULT 0 NOT NULL,
    languages text[] NOT NULL,
    cities text[] NOT NULL,
    bio text,
    qualifications text[] DEFAULT '{}'::text[] NOT NULL,
    availability public.lawyer_availability DEFAULT 'available'::public.lawyer_availability NOT NULL,
    verification_status public.verification_status DEFAULT 'unverified'::public.verification_status NOT NULL,
    verification_note text,
    proof_document_key text,
    submitted_at timestamp with time zone,
    reviewed_by uuid,
    reviewed_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);

CREATE TABLE public.message_reads (
    message_id uuid NOT NULL,
    reader_id uuid NOT NULL,
    read_at timestamp with time zone DEFAULT now() NOT NULL
);

CREATE TABLE public.messages (
    id uuid NOT NULL,
    case_id uuid NOT NULL,
    sender_id uuid NOT NULL,
    envelope jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

CREATE TABLE public.organisations (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    name text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

CREATE TABLE public.proposals (
    id uuid NOT NULL,
    case_id uuid NOT NULL,
    lawyer_id uuid NOT NULL,
    scope text NOT NULL,
    fees_paise bigint NOT NULL,
    timeline text NOT NULL,
    fee_schedule jsonb DEFAULT '[]'::jsonb NOT NULL,
    status text DEFAULT 'submitted'::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

CREATE TABLE public.sessions (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    token text NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    ip_address text,
    user_agent text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    mfa_verified boolean DEFAULT false NOT NULL
);

CREATE TABLE public.timeline_events (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    case_id uuid NOT NULL,
    type public.timeline_event_type DEFAULT 'system'::public.timeline_event_type NOT NULL,
    category text NOT NULL,
    title text NOT NULL,
    description text,
    actor_user_id uuid,
    source text,
    metadata jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

CREATE TABLE public.two_factors (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    secret text NOT NULL,
    backup_codes text NOT NULL,
    verified boolean DEFAULT true NOT NULL,
    failed_verification_count integer DEFAULT 0 NOT NULL,
    locked_until timestamp with time zone,
    last_used_step integer
);

CREATE TABLE public.users (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    email text NOT NULL,
    email_verified boolean DEFAULT false NOT NULL,
    name text NOT NULL,
    role public.user_role DEFAULT 'client'::public.user_role NOT NULL,
    phone text,
    avatar text,
    is_active boolean DEFAULT true NOT NULL,
    totp_secret text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    last_login_at timestamp with time zone,
    two_factor_enabled boolean DEFAULT false NOT NULL,
    failed_login_count integer DEFAULT 0 NOT NULL,
    locked_until timestamp with time zone
);

CREATE TABLE public.verifications (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    identifier text NOT NULL,
    token text NOT NULL,
    kind text,
    expires_at timestamp with time zone NOT NULL,
    consumed_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    payload jsonb
);

ALTER TABLE ONLY public.accounts
    ADD CONSTRAINT accounts_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT audit_logs_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.calendar_entries
    ADD CONSTRAINT calendar_entries_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.case_external_refs
    ADD CONSTRAINT case_external_refs_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.case_members
    ADD CONSTRAINT case_members_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.cases
    ADD CONSTRAINT cases_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.consent_records
    ADD CONSTRAINT consent_records_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.data_deletion_requests
    ADD CONSTRAINT data_deletion_requests_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.documents
    ADD CONSTRAINT documents_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.engagement_requests
    ADD CONSTRAINT engagement_requests_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.events
    ADD CONSTRAINT events_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.hearing_reminders
    ADD CONSTRAINT hearing_reminders_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.lawyer_profiles
    ADD CONSTRAINT lawyer_profiles_pkey PRIMARY KEY (user_id);

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT messages_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.organisations
    ADD CONSTRAINT organisations_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.proposals
    ADD CONSTRAINT proposals_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.sessions
    ADD CONSTRAINT sessions_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.timeline_events
    ADD CONSTRAINT timeline_events_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.two_factors
    ADD CONSTRAINT two_factors_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.verifications
    ADD CONSTRAINT verifications_pkey PRIMARY KEY (id);

CREATE UNIQUE INDEX accounts_provider_account_key ON public.accounts USING btree (provider, provider_account_id);

CREATE INDEX accounts_user_id_idx ON public.accounts USING btree (user_id);

CREATE INDEX audit_logs_entity_idx ON public.audit_logs USING btree (entity_type, entity_id);

CREATE INDEX calendar_case_due ON public.calendar_entries USING btree (case_id, due_at);

CREATE INDEX case_external_refs_case_id_idx ON public.case_external_refs USING btree (case_id);

CREATE UNIQUE INDEX case_members_case_user_key ON public.case_members USING btree (case_id, user_id);

CREATE INDEX case_members_user_id_idx ON public.case_members USING btree (user_id);

CREATE INDEX cases_category_city_idx ON public.cases USING btree (category, city);

CREATE INDEX cases_client_id_idx ON public.cases USING btree (client_id);

CREATE UNIQUE INDEX cases_ref_id_key ON public.cases USING btree (ref_id);

CREATE INDEX cases_status_idx ON public.cases USING btree (status);

CREATE INDEX consent_records_user_id_idx ON public.consent_records USING btree (user_id);

CREATE INDEX documents_case_id_idx ON public.documents USING btree (case_id);

CREATE UNIQUE INDEX engagement_request_case_lawyer ON public.engagement_requests USING btree (case_id, lawyer_id);

CREATE INDEX engagement_request_lawyer_idx ON public.engagement_requests USING btree (lawyer_id);

CREATE INDEX events_name_created_idx ON public.events USING btree (name, created_at);

CREATE UNIQUE INDEX hearing_recipient_key ON public.hearing_reminders USING btree (entry_id, recipient_id);

CREATE INDEX message_case_time ON public.messages USING btree (case_id, created_at);

CREATE UNIQUE INDEX message_reader_key ON public.message_reads USING btree (message_id, reader_id);

CREATE UNIQUE INDEX proposal_case_lawyer ON public.proposals USING btree (case_id, lawyer_id);

CREATE UNIQUE INDEX sessions_token_key ON public.sessions USING btree (token);

CREATE INDEX sessions_user_id_idx ON public.sessions USING btree (user_id);

CREATE INDEX timeline_events_case_id_idx ON public.timeline_events USING btree (case_id, created_at);

CREATE UNIQUE INDEX two_factors_user_id_key ON public.two_factors USING btree (user_id);

CREATE UNIQUE INDEX users_email_key ON public.users USING btree (email);

CREATE UNIQUE INDEX verifications_token_key ON public.verifications USING btree (token);

ALTER TABLE ONLY public.accounts
    ADD CONSTRAINT accounts_user_id_users_id_fk FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;

ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT audit_logs_actor_user_id_users_id_fk FOREIGN KEY (actor_user_id) REFERENCES public.users(id) ON DELETE SET NULL;

ALTER TABLE ONLY public.calendar_entries
    ADD CONSTRAINT calendar_entries_assigned_to_users_id_fk FOREIGN KEY (assigned_to) REFERENCES public.users(id);

ALTER TABLE ONLY public.calendar_entries
    ADD CONSTRAINT calendar_entries_case_id_cases_id_fk FOREIGN KEY (case_id) REFERENCES public.cases(id) ON DELETE CASCADE;

ALTER TABLE ONLY public.calendar_entries
    ADD CONSTRAINT calendar_entries_created_by_users_id_fk FOREIGN KEY (created_by) REFERENCES public.users(id);

ALTER TABLE ONLY public.case_external_refs
    ADD CONSTRAINT case_external_refs_case_id_cases_id_fk FOREIGN KEY (case_id) REFERENCES public.cases(id) ON DELETE CASCADE;

ALTER TABLE ONLY public.case_external_refs
    ADD CONSTRAINT case_external_refs_created_by_users_id_fk FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE SET NULL;

ALTER TABLE ONLY public.case_members
    ADD CONSTRAINT case_members_case_id_cases_id_fk FOREIGN KEY (case_id) REFERENCES public.cases(id) ON DELETE CASCADE;

ALTER TABLE ONLY public.case_members
    ADD CONSTRAINT case_members_invited_by_users_id_fk FOREIGN KEY (invited_by) REFERENCES public.users(id) ON DELETE SET NULL;

ALTER TABLE ONLY public.case_members
    ADD CONSTRAINT case_members_user_id_users_id_fk FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;

ALTER TABLE ONLY public.cases
    ADD CONSTRAINT cases_client_id_users_id_fk FOREIGN KEY (client_id) REFERENCES public.users(id) ON DELETE RESTRICT;

ALTER TABLE ONLY public.cases
    ADD CONSTRAINT cases_lawyer_id_users_id_fk FOREIGN KEY (lawyer_id) REFERENCES public.users(id) ON DELETE SET NULL;

ALTER TABLE ONLY public.consent_records
    ADD CONSTRAINT consent_records_user_id_users_id_fk FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;

ALTER TABLE ONLY public.data_deletion_requests
    ADD CONSTRAINT data_deletion_requests_user_id_users_id_fk FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;

ALTER TABLE ONLY public.documents
    ADD CONSTRAINT documents_case_id_cases_id_fk FOREIGN KEY (case_id) REFERENCES public.cases(id) ON DELETE CASCADE;

ALTER TABLE ONLY public.documents
    ADD CONSTRAINT documents_uploaded_by_users_id_fk FOREIGN KEY (uploaded_by) REFERENCES public.users(id) ON DELETE RESTRICT;

ALTER TABLE ONLY public.engagement_requests
    ADD CONSTRAINT engagement_requests_case_id_cases_id_fk FOREIGN KEY (case_id) REFERENCES public.cases(id) ON DELETE CASCADE;

ALTER TABLE ONLY public.engagement_requests
    ADD CONSTRAINT engagement_requests_lawyer_id_users_id_fk FOREIGN KEY (lawyer_id) REFERENCES public.users(id) ON DELETE CASCADE;

ALTER TABLE ONLY public.events
    ADD CONSTRAINT events_case_id_cases_id_fk FOREIGN KEY (case_id) REFERENCES public.cases(id) ON DELETE SET NULL;

ALTER TABLE ONLY public.events
    ADD CONSTRAINT events_user_id_users_id_fk FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE SET NULL;

ALTER TABLE ONLY public.hearing_reminders
    ADD CONSTRAINT hearing_reminders_entry_id_calendar_entries_id_fk FOREIGN KEY (entry_id) REFERENCES public.calendar_entries(id) ON DELETE CASCADE;

ALTER TABLE ONLY public.hearing_reminders
    ADD CONSTRAINT hearing_reminders_recipient_id_users_id_fk FOREIGN KEY (recipient_id) REFERENCES public.users(id) ON DELETE CASCADE;

ALTER TABLE ONLY public.lawyer_profiles
    ADD CONSTRAINT lawyer_profiles_reviewed_by_users_id_fk FOREIGN KEY (reviewed_by) REFERENCES public.users(id) ON DELETE SET NULL;

ALTER TABLE ONLY public.lawyer_profiles
    ADD CONSTRAINT lawyer_profiles_user_id_users_id_fk FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;

ALTER TABLE ONLY public.message_reads
    ADD CONSTRAINT message_reads_message_id_messages_id_fk FOREIGN KEY (message_id) REFERENCES public.messages(id) ON DELETE CASCADE;

ALTER TABLE ONLY public.message_reads
    ADD CONSTRAINT message_reads_reader_id_users_id_fk FOREIGN KEY (reader_id) REFERENCES public.users(id) ON DELETE CASCADE;

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT messages_case_id_cases_id_fk FOREIGN KEY (case_id) REFERENCES public.cases(id) ON DELETE CASCADE;

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT messages_sender_id_users_id_fk FOREIGN KEY (sender_id) REFERENCES public.users(id);

ALTER TABLE ONLY public.proposals
    ADD CONSTRAINT proposals_case_id_cases_id_fk FOREIGN KEY (case_id) REFERENCES public.cases(id) ON DELETE CASCADE;

ALTER TABLE ONLY public.proposals
    ADD CONSTRAINT proposals_lawyer_id_users_id_fk FOREIGN KEY (lawyer_id) REFERENCES public.users(id);

ALTER TABLE ONLY public.sessions
    ADD CONSTRAINT sessions_user_id_users_id_fk FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;

ALTER TABLE ONLY public.timeline_events
    ADD CONSTRAINT timeline_events_actor_user_id_users_id_fk FOREIGN KEY (actor_user_id) REFERENCES public.users(id) ON DELETE SET NULL;

ALTER TABLE ONLY public.timeline_events
    ADD CONSTRAINT timeline_events_case_id_cases_id_fk FOREIGN KEY (case_id) REFERENCES public.cases(id) ON DELETE CASCADE;

ALTER TABLE ONLY public.two_factors
    ADD CONSTRAINT two_factors_user_id_users_id_fk FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;

