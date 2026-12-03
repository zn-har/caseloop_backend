# Deployment posture (cost-efficient, India-resident)

Status: **decided 2026-11-19** · Supersedes the hosting bullet in
`ARCHITECTURE-MVP.md` §3 and Phase 0 · Owner: solo founder

The MVP constraint that decides everything here is from §1 of the architecture
doc: **data residency in India is a vendor-selection rule, not just a region
setting.** A cheap deployment that stores Indian legal data in Singapore is not
cheap — it contradicts the product's core claim.

## Decision

**Primary: Oracle Cloud Infrastructure (OCI), Mumbai home region, Always Free
compute upgraded to Pay As You Go.** One Ampere A1 VM (arm64) runs the whole
Compose stack — web + API + Postgres + Redis + Caddy. Documents and backups go
to OCI Object Storage (Mumbai) or S3 `ap-south-1`.

**Fallback: one 2 GB VPS in India** (DigitalOcean Bangalore / Linode Mumbai /
Vultr Mumbai) running the identical Compose stack if OCI signup, capacity, or
account policy gets in the way. The stack is portable; switching is an
afternoon, not a migration.

- Expected cost: **~$0–3/month** on OCI within the Always Free limits; the VPS
  fallback is ~$16–24/month.
- Same `docker-compose` shape you already run locally — production is not a
  second architecture, just a second `.env`.
- Upgrade path is additive: move Postgres to Supabase Mumbai ($25) or a second
  API box behind a load balancer when usage (not fear) demands it.

```
                    Internet
                        │
                   Caddy :443            TLS via Let's Encrypt,
                        │                one origin → no CORS
          ┌─────────────┴─────────────┐
          │                           │
    apps/web (:3000)           apps/api (:4000)
    Next.js standalone          FastAPI
                                │
                                ├─ Internal Better Auth + Drizzle migrations
          │                           │
          └─────────┬─────────────────┘
                    │
        ┌───────────┴───────────┐
   Postgres 17 (:5432)     Redis 7 (:6379)
   RLS policies apply      sessions, rate limits,
                           BullMQ, SSE fan-out
                    │
        OCI Object Storage / S3 ap-south-1
        documents + nightly pg_dump
```

One always-on VM. Not a cluster, not a managed platform — the backup discipline
below is what replaces HA at this stage.

## Why OCI for the MVP (and the fine print)

Verified against Oracle's Always Free docs on 2026-11-19:

| Always Free item | Allowance | Relevance |
|---|---|---|
| Ampere A1 compute | **2 OCPU / 12 GB** (was 4 / 24 before 2026) | Runs web + API + Postgres + Redis with headroom; better than any $12 VPS |
| AMD micro VMs | 2 × 1 GB | Too small for the full stack; useful for a separate staging box |
| Block storage | 200 GB total (boot + block) | Plenty for Postgres + local artifacts |
| Object storage | 20 GB combined, 50k API requests/month | Enough for MVP documents; then ~$0.025/GB-month |
| Outbound transfer | **10 TB/month** | Removes the document-download bill the architecture doc worried about |
| Email Delivery | 3,000 emails/month | Covers verification, reset, and hearing reminders |
| Load balancer | 1 × flexible, 10 Mbps | Free, if a second API box is ever needed |

**The catches — plan around them, don't discover them:**

1. **Idle reclamation.** Always Free instances can be reclaimed if, over 7
   days, CPU 95th percentile < 20%, network < 20%, and memory < 20% (A1 only).
   A quiet MVP is exactly that profile. Upgrading to PAYG is the mitigation —
   Oracle's docs state Always Free resources remain free after the upgrade,
   and idle reclamation applies to Always Free instances. Get that in writing
   during signup if support will confirm it.
2. **A1 capacity.** "Out of host capacity" is common in Always Free tenancies,
   especially in popular regions. PAYG improves availability; otherwise retry
   across availability domains. If you cannot get the A1 instance, use the VPS
   fallback rather than fighting it for a week.
3. **Home region is permanent.** Choose Mumbai (or Hyderabad) at signup.
   Always Free resources only exist in the home region.
4. **2 OCPU / 12 GB is the entitlement to budget for.** Community reports of
   4 / 24 persisting on PAYG are not a plan. If you get more, it's a bonus.
5. **Single VM, no SLA.** Backups are the availability story: nightly
   `pg_dump` off-box, restore drill tested, objects copied to a second bucket
   or provider.
6. **Object Storage S3 compatibility needs a spike.** The S3-compatible API
   exists but has quirks. Keep storage behind a small `StorageProvider`
   interface in the API (same pattern as `CourtDataProvider`); implement it
   against S3 first, then test OCI's S3-compat endpoint. If it misbehaves,
   point at S3 `ap-south-1` for ~$1–3/month.

OCI is worth it because the downside is fully reversible: the same Compose
stack runs on a VPS, and the data is standard Postgres + object storage.

## Why not the "guided platform" the doc originally recommended

Checked 2026-11-19, because the assumption had aged badly:

| Option | India region? | Verdict |
|---|---|---|
| Railway | No (Singapore closest) | Fails residency |
| Fly.io | **No** — region list has no Mumbai | Fails residency |
| Render | No (Singapore closest) | Fails residency |
| Vercel + Neon + Upstash | Neon has **no** India region (US/EU/Singapore/Sydney/São Paulo only) | Fails residency at the DB layer |
| Vercel + Supabase Mumbai + Upstash | Supabase Mumbai ✅; Upstash Mumbai needs verification | Workable, but 4 vendors to pay and monitor; Vercel functions are a poor fit for long-lived SSE |
| AWS ECS Fargate + RDS + ElastiCache, `ap-south-1` | Yes | ~$60–150/mo before traffic; right answer at scale, wrong answer now |
| **OCI Mumbai: Ampere A1 Always Free + PAYG** | Yes (Mumbai, Hyderabad) | **Chosen** — free within the documented limits, 12 GB RAM, 10 TB egress |
| Single India VPS (DO Bangalore / Linode Mumbai / Vultr Mumbai) | Yes | **Fallback** — ~$16–24/mo, zero signup risk, same Compose stack |

The pattern: every cheap "PaaS with a free tier" is in the US, EU, or
Singapore. India residency costs either a VPS, AWS prices, or a hyperscaler's
free tier — and OCI is the only one of those three that exists. A VM (free or
paid) is also the only option where the API can hold 2,000 SSE connections
without fighting a serverless timeout.

The VPS row is not a rejected option; it is the escape hatch. If OCI signup
asks for a card you cannot use, or A1 capacity never frees up, you spend an
afternoon on the VPS instead of a week fighting a console.

## Monthly cost at MVP scale

| Item | Choice | Cost |
|---|---|---|
| Compute | OCI Ampere A1, 2 OCPU / 12 GB (Always Free) | $0 |
| Boot + block storage | 200 GB included; Postgres lives here | $0 |
| Postgres | same VM (self-managed) | $0 |
| Redis | same VM (self-managed) | $0 |
| TLS | Caddy + Let's Encrypt | $0 |
| Documents | OCI Object Storage, ≤20 GB included | $0 |
| Egress | 10 TB/month included | $0 |
| Backups | nightly `pg_dump` → S3 `ap-south-1` (off-tenancy, a few GB) | ~$0.50 |
| Email | OCI Email Delivery, 3,000/month included | $0 |
| Errors | self-hosted GlitchTip on the same VM | $0 |
| Uptime | UptimeRobot free tier | $0 |
| Domain | `.in` | ~₹900/year |
| **Total** | | **~$0–3/month** (overage buffer) |

The $0–3 range is deliberate: the free allowances cover the MVP but a PAYG
account bills small overages without ceremony (extra object storage at ~$0.025
GB-month, snapshots, an unusual traffic month). Set a **$5 monthly budget
alert** so "free" cannot quietly become a surprise.

One free-tier boundary to design against: **the 20 GB object-storage allowance
is shared** between case documents and backup copies. That makes a document
quota per case a product decision, not an afterthought, and it is the reason
the nightly `pg_dump` goes to a *second* provider (S3 `ap-south-1`, ~$0.50/mo
for a few GB) rather than doubling up inside OCI.

The money saved buys time, not risk: this is one VM with no SLA, so backups
are the availability story. Nightly `pg_dump`, off-box and off-tenancy, with a
restore drill that has actually been run — not a nice-to-have.

## Application stack

The planned Compose deployment places Next.js, FastAPI, and the internal Better Auth
service on the Mumbai VM. Route public requests through Caddy and keep the
identity listener private. The loopback development listener must share a
network namespace with FastAPI, or the production packaging must provide a
private service address. PostgreSQL and the existing Drizzle migrations
continue to enforce row-level security.

**Changes / corrections to the architecture doc:**

1. **Postgres:** self-hosted on the OCI VM is the MVP default. Supabase Mumbai
   (`ap-south-1`) is confirmed as the managed option; **Neon is out** (no
   India region). Same Postgres 17, same migrations, same RLS.
2. **Object storage:** OCI Object Storage (Mumbai) inside the free tier, or
   **S3 `ap-south-1`** at ~$1–3/month. **Not Cloudflare R2** — R2 offers no
   India jurisdiction guarantee, so it cannot satisfy the "vendor must
   contractually store data in India" rule. R2's zero egress is tempting;
   residency wins. Either way it goes behind the `StorageProvider` interface.
3. **Error tracking:** Sentry has no India data plane. Use self-hosted
   GlitchTip on the same VM, or Sentry with a strict PII-scrubbing policy
   documented in the vendor register.
4. **Redis:** run on the VM at MVP scale. Managed (Upstash Mumbai — verify the
   region first) only when a second API box needs shared pub/sub.
5. **Email:** OCI Email Delivery (3,000/month free, Mumbai) for verification,
   reset, and the day-before hearing reminder. SES `ap-south-1` is the
   equivalent alternative. Resend/Postmark are US/EU.
6. **Arm64:** the A1 shape is ARM. Node 24, Postgres, Redis, Caddy, and Next.js
   all publish arm64 images, but build images for `linux/arm64` explicitly
   (`docker buildx build --platform linux/arm64`). This is the one place where
   OCI costs a little setup time; a VPS would be amd64.

## Scale triggers (upgrade only when measured)

| Trigger | Move |
|---|---|
| OCI account, capacity, or reclaim terms become a distraction | VPS fallback (same Compose stack, ~$16–24/mo) |
| Postgres backups/restores become a weekly chore | Supabase Mumbai (Pro, $25) |
| API CPU saturated during court-hours bursts | second VM/replica + the free 10 Mbps load balancer |
| Document storage crosses ~20 GB | stay on Object Storage and pay ~$0.025/GB, or revisit S3 `ap-south-1` |
| First paying advocates | staging environment + Terraform, in that order |

The load check in `ARCHITECTURE-MVP.md` §8 still holds: two small API tasks
carry 100k registered users. One VM runs the first year.

## Open items (verify at signup, record in the vendor register)

- [ ] **Home region = Mumbai at signup.** It is permanent for the tenancy, and
      Always Free resources exist only in the home region. Getting this wrong
      means a new account.
- [ ] **Upgrade to PAYG after the instance is running**, and ask support to
      confirm in writing that Always Free resources stay free and that idle
      reclamation does not apply to the PAYG account. If the answer is "no",
      the VPS fallback becomes the decision.
- [ ] **Budget alert at $5/month** plus a cost-anomaly rule, so free-tier
      overage is visible the day it happens.
- [ ] **Provision the A1 instance early** and record the fallback: if
      "out of host capacity" persists across availability domains for more
      than a few days, take the VPS.
- [ ] **Object Storage S3-compatibility spike** — presign, upload, download,
      delete against the real endpoint before Phase 2 document work depends
      on it. If the S3-compat API misbehaves, use S3 `ap-south-1` and keep the
      `StorageProvider` implementation unchanged.
- [ ] **Off-tenancy backups.** Copy the nightly `pg_dump` somewhere outside
      the OCI tenancy (S3 `ap-south-1` or a second provider). A backup that
      lives only in the account it is protecting is not a backup.
- [ ] VM hardening: non-root deploy user, key-only SSH, OCI security list open
      on 22/80/443 only, unattended upgrades, autostart on reboot.
- [ ] Email: sender/domain verification for OCI Email Delivery (or SES
      production access if that path is taken).
- [ ] GlitchTip (or Sentry + PII scrubbing) decision written into the vendor
      register.

## What this means for the build

Nothing in Phases 1–2 changes. The Compose file remains the deployment
artifact; production is a second `.env`. Phase 1's "staging deploy preview"
runs as a second Compose project on the same A1 VM under a `staging.` hostname
— separate database, separate bucket prefix, same images. A new platform
arrives only with the first paying advocate.
