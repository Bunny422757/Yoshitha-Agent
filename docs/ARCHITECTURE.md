# Architecture

## Phase 1 topology

```mermaid
flowchart LR
    Browser -->|Local HTTP| Vite[React and Vite]
    Vite -->|API proxy| API[FastAPI modular backend]
    API -->|Async SQLAlchemy and psycopg| PG[(PostgreSQL and pgvector)]
    API -->|Async redis-py| Redis[(Redis sessions and login limits)]
    Migration[Alembic and local provisioning] -->|Administrative role| PG
    API --> Providers[STT, TTS, LLM and telephony interfaces]
    Providers --> Mock[Deterministic local implementations]
```

- `app/main.py` creates the API, manages dependency lifecycles, and serves `/health/live` and `/health/ready`. Readiness checks the applied Alembic revision, the vector extension, runtime-role safety and Redis, with bounded timeouts.
- `app/api.py` handles session endpoints, dashboard counts, and agent list, detail and creation. API responses stay within `/api/v1` and the browser uses same-origin relative URLs.
- `app/security.py`, `app/database.py` and `app/observability.py` handle authenticated principals, roles, tenant context, rate limiting, auditing, and structured request logs. Writes and their agent audit entries commit in one PostgreSQL transaction.
- `app/models.py` and `alembic/` define durable organization, telecalling, real estate and financial records. Redis is currently ephemeral. No queue consumer, campaign scheduler, or event publisher is running.
- `app/providers.py` defines typed contracts for streamed STT, streamed TTS, streamed LLM generation, and a telephony request receipt. The injected mock bundle yields fixed multilingual transcript and response text, silent audio, and a simulated receipt. The application exposes no mock call button or telephony network route.
- `frontend/` uses React, Vite, TypeScript and Tailwind. The dashboard, agent configuration, Voice Playground, Knowledge Base, Retrieval Playground, Telephony Playground and Call History are active. Campaigns, Contacts and Leads, Site Visits, Analytics, Usage and Billing, and Settings are labeled as planned.

## Business context and knowledge quality

Phase 3 uses a tenant-scoped document approval workflow and an exact local hybrid search for approved evidence. [Retrieval architecture](RAG_ARCHITECTURE.md)

Yoshitha Infra describes property development in Telangana and Andhra Pradesh, with project listings and NRI support. The application uses those categories to inform property enquiry, follow-up, lead qualification and site visit workflows. Phase 1 includes no property facts, listings, prices, approvals or legal guidance from the public site. Future retrieval requires company-reviewed sources with effective dates, accuracy ownership and expiry rules. [Yoshitha Infra home](https://www.yoshithainfra.in/) · [About Yoshitha Infra](https://www.yoshithainfra.in/about-us.html) · [NRI support](https://www.yoshithainfra.in/nri-support.html)

## Dependency and provider decisions

- Python 3.12, FastAPI, SQLAlchemy 2.0 async and Psycopg 3 are the backend runtime. Alembic uses the synchronous driver for migrations. Native Windows Uvicorn selects a compatible asyncio loop. [FastAPI async](https://fastapi.tiangolo.com/async/) · [SQLAlchemy PostgreSQL dialect](https://docs.sqlalchemy.org/en/20/dialects/postgresql.html#psycopg) · [Alembic](https://alembic.sqlalchemy.org/en/latest/cookbook.html) · [Psycopg async](https://www.psycopg.org/psycopg3/docs/advanced/async.html)
- PostgreSQL 16 with pgvector and Redis 7.4 are the local services. Compose checks service health and waits for the migration job before starting the API. [pgvector images](https://github.com/pgvector/pgvector#docker) · [redis-py asyncio](https://redis.io/docs/latest/develop/clients/redis-py/async/) · [Compose dependencies](https://docs.docker.com/compose/how-tos/startup-order/)
- Node.js 24 runs Vite 8 and Vitest 4. Tailwind uses its Vite plugin. Playwright uses Chromium. Exact Python and JavaScript dependency resolutions are committed in `uv.lock` and `package-lock.json`. [Vite requirements](https://v8.vite.dev/guide/) · [Tailwind Vite integration](https://tailwindcss.com/docs/installation/using-vite) · [Vitest](https://vitest.dev/guide/) · [Playwright](https://playwright.dev/docs/intro)
- Phase 2 targets `saaras:v4` Realtime WebSockets for interim and final transcripts and `bulbul:v4-flash` for synthesized speech. Plivo documents bidirectional WebSocket audio, stream interruption controls, and signed connections. Verify codecs, service availability, and billed units end to end during integration. [Sarvam Realtime STT](https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/realtime-streaming) · [Bulbul models](https://docs.sarvam.ai/api/api-guides-tutorials/models/bulbul) · [Plivo Audio Streaming](https://docs.plivo.com/docs/voice-agents/audio-streaming/concepts/audio-streaming-guide)

## Growth path

Phase 2 adds the [browser voice pipeline](VOICE_ENGINE.md) to the existing API process. The browser uses an AudioWorklet and bounded WebSocket audio frames. Each authenticated connection owns its VAD, conversation state and generation IDs. An explicit provider setting selects local mocks or Sarvam streaming adapters. Redis coordinates session admission across API workers and the existing PostgreSQL schema continues to protect tenant data.

Keep lead management, consent, appointments, retrieval, analytics, billing and telephony in the modular backend. Introduce a separate process for async jobs when dispatch or ingestion needs its own scaling and failure handling. Use PostgreSQL as the durable source, an outbox to publish committed work, and Redis for queue delivery and short-lived state. Workers acknowledge messages after idempotent processing and recover abandoned work. Version events around call lifecycle stages and usage records. A future voice process owns each WebSocket, cancels in-flight generation on interruption, and records turn-level latency and provider usage independently of the dashboard.
