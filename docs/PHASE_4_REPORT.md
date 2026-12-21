# Phase 4 implementation report

## Delivered

Phase 4 implements an authenticated simulated telephony stack inside Yoshitha Agent. The application provides a durable call lifecycle, mandatory eligibility checks, a provider-independent admission and dispatch service, and bidirectional telephone media reusing the Phase 2 voice engine and Phase 3 approved evidence. Telephony Playground and Call History include status, outcomes, timelines, masked numbers, search, filters, pagination, export and optional authorized transcripts. Callback, site visit and human assistance requests enter a pending staff queue after confirmation.

- [Architecture and diagram](TELEPHONY_ARCHITECTURE.md)
- [Provider adapter and activation prerequisites](PLIVO_INTEGRATION.md)
- [Lifecycle and accounting](CALL_LIFECYCLE.md)
- [Consent and security controls](TELEPHONY_SECURITY.md)
- [Load, latency and retrieval evaluation](TELEPHONY_EVALUATION.md)

Migration `0003_telephony` adds tenant-scoped telephone calls, idempotent events and confirmed handoffs. It extends contacts and consents and permits manual jobs without campaign associations. The runtime role has narrow table privileges. Database timestamps and a Decimal, per-session usage ledger separate connected seconds, synthetic pulse-billed seconds, media, infrastructure, speech usage and provider-fee estimates.

## Verification

The suite passed **91 backend tests**, **3 frontend unit tests**, and **5 Chromium browser tests**. The production frontend build and Docker PostgreSQL, Redis, backend and frontend readiness checks passed. The backend suite used the real local database and Redis, including migration upgrade/downgrade on a disposable database, role permissions, missing and withdrawn consent, duplicate events, suppression enforcement, malformed media, call expiry, disconnect cleanup and an approved knowledge response in a telephone session.

The virtual workload started 300 attempts in one hour of simulated time, of which 201 answered. The largest zero-failure synchronized burst was 25 sessions. After the backpressure fix, the final paced wave completed all 50 sessions with 959 ms P95 response time, 218 ms P95 loopback interruption-to-clear time, and 14.39 s P95 queue time. The 36-question contact-routing challenge improved from 21 to 32 correct classifications. The frozen Phase 3 held-out set reached 100% grounded-answer correctness in the Phase 4 run. [Full evaluation and resource measurements](TELEPHONY_EVALUATION.md)

## Code and evidence

- Backend modules are under `backend/app/telephony/`. The phase updates the FastAPI lifespan, database/provisioning and voice transport integration.
- The console is in `frontend/src/telephone/`. Browser coverage lives in `frontend/e2e/telephone.spec.ts`. Backend coverage includes provider contract and replay tests, audio bounds, idempotency, queue recovery, timeout and disconnect, consent, suppression and tenant isolation.
- Load and retrieval inputs are in `backend/evaluation/`. The synthetic screenshots are in the local ignored `telephone-evidence/` directory as `telephony-playground.png` and `call-history.png`.
- Verified health endpoints are [FastAPI readiness](http://127.0.0.1:8000/health/ready) and the [local dashboard](http://127.0.0.1:5173/). [Windows and Docker launch instructions](../README.md)

## Operating limits and the next phase

Coforge, live speech and live telephone traffic remained disabled. No calls were placed, and actual carrier and speech charges were ₹0. The model receives no permission to confirm an appointment or complete a handoff. Rate-card values and traffic outcomes are simulated. Actual operating or commercial pricing has yet to be verified.

Phase 5 needs approved business KYC and number provisioning, a mapped consent and preference process, authorized public TLS ingress, live signed webhook and carrier-media interoperability checks, CDR reconciliation, real per-minute cost data, and a staff reservation/callback workflow. Expansion beyond the verified test profile should repeat load measurements across independent replicas and production-equivalent dependencies. Held and transferred calls are lifecycle simulations, and the customer media codec is limited to the selected G.711 profile.

Downgrade is verified on a disposable database. A database containing direct call jobs requires a data-preserving rollback plan because the earlier schema made the campaign reference mandatory.
