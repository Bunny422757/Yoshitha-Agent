# Yoshitha Agent

Yoshitha Infra’s multilingual AI assistant. The signed-in dashboard shows organization-specific counts, agent configurations, and service health. The Voice Playground supports browser-only sessions in Telugu, Hindi, English, or automatic language detection. It starts in local mock mode. Live browser voice has a separate backend opt-in. Telephony remains simulated.

Phase 3 adds an administrator Knowledge Base and Retrieval Playground. The voice engine can answer from approved tenant knowledge using local hybrid search, verified facts and deterministic multilingual templates. Website imports enter draft review. [Knowledge Base](docs/KNOWLEDGE_BASE.md) · [Retrieval architecture](docs/RAG_ARCHITECTURE.md) · [Benchmark](docs/RETRIEVAL_EVALUATION.md) · [Data governance](docs/DATA_GOVERNANCE.md)

[Phase 3 implementation and verification report](docs/PHASE_3_REPORT.md)

Phase 4 adds **Telephony Playground** and **Call History** for authenticated simulated inbound and outbound calls. An administrator can create fictional fixture contacts, select an agent, answer a simulated call, connect media, and review call outcomes. The simulator uses the same approved knowledge as the browser voice engine. [Telephony architecture](docs/TELEPHONY_ARCHITECTURE.md) · [Call lifecycle](docs/CALL_LIFECYCLE.md) · [Plivo contract and activation](docs/PLIVO_INTEGRATION.md) · [Telephony security](docs/TELEPHONY_SECURITY.md)

[Phase 4 report](docs/PHASE_4_REPORT.md) · [Simulated load and retrieval evaluation](docs/TELEPHONY_EVALUATION.md)

Phase 4.1 adds an authorization-gated Sarvam browser voice pilot, including streaming contracts, approved-knowledge routing, interruption cancellation, and per-stage timing and usage. The local stack defaults to mock mode. [Sarvam pilot setup and evaluation](docs/LIVE_VOICE_PILOT.md) · [Phase 4.1 report](docs/PHASE_4_1_REPORT.md)

The operations workflow connects agent configuration, consent-aware lead receipts, simulated campaigns and commercial projections. [Competitive assessment, setup and production release gates](docs/COMPETITIVE_IMPLEMENTATION.md)

## Start on Windows with Docker Desktop

Use Docker Desktop with Linux containers and the Docker Compose plugin, then run these commands in PowerShell from the repository root.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup-local.ps1
docker compose up --build -d --wait
docker compose ps -a
docker compose run --rm --no-deps migrate python -m app.bootstrap --organization yoshitha --name 'Yoshitha Infra' --email admin@example.com
```

Enter a unique local password of 12–128 characters when prompted. Open [the dashboard](http://127.0.0.1:5173/) and sign in with workspace `yoshitha`, the email above, and the password you entered. Bootstrap creates a fresh organization, so run it once per slug. Use synthetic data and keep generated `.env` values private. The setup script creates URL-safe service passwords only when `.env` is absent.

| Service | Local address | Purpose |
| --- | --- | --- |
| Dashboard | `http://127.0.0.1:5173/` | React UI and same-origin API proxy |
| API liveness | `http://127.0.0.1:8000/health/live` | Process response |
| API readiness | `http://127.0.0.1:8000/health/ready` | PostgreSQL revision, pgvector, runtime role and Redis |
| PostgreSQL | `127.0.0.1:55432` | Docker database for local development |
| Redis | `127.0.0.1:56379` | Password-protected local session store |

`docker compose down` stops the stack and keeps the PostgreSQL volume. `docker compose logs backend migrate` shows local application and migration output. `docker compose config --quiet` validates Compose without printing resolved secrets. Keep service passwords aligned with the database volume once initialized. A Redis restart invalidates existing sessions.

If an approved network proxy intercepts registry HTTPS, pass its trusted PEM CA to BuildKit as an optional build secret named `dependency_ca`. Both Dockerfiles consume it during dependency installation. With the PEM saved outside source control, use this local Compose override from the repository root and select it with `docker compose -f compose.yaml -f compose.ca.local.yaml up --build -d --wait`.

```yaml
services:
  migrate:
    build:
      secrets: [dependency_ca]
  backend:
    build:
      secrets: [dependency_ca]
  frontend:
    build:
      secrets: [dependency_ca]
secrets:
  dependency_ca:
    file: .local/dependency-ca.pem
```

## Native Windows API and frontend

Install Python 3.12 (or let [uv](https://docs.astral.sh/uv/getting-started/installation/) install it), uv, and Node.js 24 LTS. This workflow runs the API and UI on Windows and keeps the databases in Docker. Stop the Compose frontend and backend if they occupy the ports.

**PowerShell terminal 1**, from the repository root.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup-local.ps1
docker compose stop frontend backend
docker compose up -d --wait db redis
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force
. .\scripts\use-local-services.ps1
Set-Location backend
uv sync --locked --python 3.12
uv run --no-sync python -m app.knowledge.install_model e5-small
uv run --no-sync alembic upgrade head
uv run --no-sync python -m app.provision
# Run for a fresh workspace only.
uv run --no-sync python -m app.bootstrap --organization yoshitha --name 'Yoshitha Infra' --email admin@example.com
Remove-Item Env:YA_MIGRATION_DATABASE_URL
uv run --no-sync uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000 --loop app.database:selector_loop_factory --no-access-log --no-proxy-headers --ws websockets --ws-max-size 4096 --ws-max-queue 16 --ws-per-message-deflate false
```

Psycopg’s async connection requires a selector loop on Windows. Docker’s Linux runtime uses Uvicorn’s default loop. [Psycopg async documentation](https://www.psycopg.org/psycopg3/docs/advanced/async.html)

**PowerShell terminal 2**, from the repository root.

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

For Docker, run the same model installation command from the backend directory on Windows, return to the root and run `docker compose up --build -d --wait`. The backend reads the ignored model directory through a read-only mount. A model-free installation starts with lexical retrieval; re-index existing documents after installing the model.

Docker website crawling uses its Linux trust store. If an authorized corporate HTTPS inspection CA is required, mount its approved public PEM in a local override and set `YA_KNOWLEDGE_CA_FILE` inside the backend. Keep the BuildKit secret for package installation. This setting adds the supplied issuer to the crawler’s TLS context while preserving certificate and hostname checks. The native API uses the Windows trust store.

```yaml
services:
  backend:
    environment:
      YA_KNOWLEDGE_CA_FILE: /run/secrets/knowledge_ca
    secrets: [knowledge_ca]
secrets:
  knowledge_ca:
    file: .local/dependency-ca.pem
```

Save the optional override to `.local/compose.knowledge-ca.yaml` and run from the repository root.

```powershell
docker compose -f compose.yaml -f compose.ca.local.yaml -f .local/compose.knowledge-ca.yaml up --build -d --wait
```

## Automated tests

Run the backend suite against the local Compose PostgreSQL and Redis services. The integration fixture creates and removes its own randomly named database, database role, and Redis keys. With test service variables absent, only unit checks run. Integration covers migration upgrade, schema drift, downgrade/re-upgrade in an isolated database, login, authorization, row-level security, validation, audit records, constraints, CORS, rate limiting, and dependency readiness.

```powershell
docker compose up -d --wait db redis
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force
. .\scripts\use-local-services.ps1
$env:YA_TEST_MIGRATION_DATABASE_URL = $env:YA_MIGRATION_DATABASE_URL
$env:YA_TEST_REDIS_URL = $env:YA_REDIS_URL
Set-Location backend
uv sync --locked --python 3.12
uv run --no-sync python -m pytest -q
```

For frontend unit and build checks, use a new PowerShell session and run from the repository root. For browser tests, start the application first and bootstrap a synthetic administrator. Browser tests create synthetic agent records in that test workspace.

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run build
npm.cmd test
npx.cmd playwright install chromium --only-shell
$env:YA_E2E_ORGANIZATION = 'yoshitha'
$env:YA_E2E_EMAIL = 'admin@example.com'
$testPassword = Read-Host 'Synthetic administrator password' -AsSecureString
$env:YA_E2E_PASSWORD = (New-Object System.Net.NetworkCredential('', $testPassword)).Password
try { npm.cmd run test:e2e } finally { Remove-Item Env:YA_E2E_PASSWORD; Remove-Variable testPassword }
```

## Configuration

| Variable | Purpose |
| --- | --- |
| `POSTGRES_ADMIN_PASSWORD`, `POSTGRES_APP_PASSWORD`, `REDIS_PASSWORD` | Unique local passwords in the root `.env`, used by Compose and the Windows helper. Example values are placeholders. |
| `YA_DATABASE_URL`, `YA_REDIS_URL` | Required application DSNs. Use `postgresql+psycopg://` and `redis://` for the local stack. |
| `YA_MIGRATION_DATABASE_URL` | Privileged database DSN for migrations, runtime-role provisioning, and bootstrap. |
| `YA_BOOTSTRAP_PASSWORD` | Optional one-time password input for noninteractive local bootstrap. Omit it to use the hidden prompt. |
| `YA_ENVIRONMENT` | `local` by default, `test` for test tooling, or `production` for stricter cookie and origin validation. |
| `YA_ALLOWED_ORIGINS`, `YA_TRUSTED_HOSTS`, `YA_SECURE_COOKIE` | JSON origin and host lists plus a boolean. Secure cookies default on. The local Compose and Windows configurations use HTTP on loopback. |
| `YA_SESSION_SECONDS`, `YA_LOGIN_ATTEMPTS`, `YA_LOGIN_WINDOW_SECONDS`, `YA_REDIS_NAMESPACE` | Session TTL, login limits per host and account, limit window, and Redis key prefix. Defaults are 28,800 seconds, 10 attempts, 60 seconds, and `yoshitha`. |
| `YA_LOG_LEVEL` | Structured application log severity threshold. Defaults to `INFO`. |
| `YA_STT_PROVIDER`, `YA_TTS_PROVIDER`, `YA_LLM_PROVIDER`, `YA_TELEPHONY_PROVIDER` | Phase 1 accepts `mock`. `YA_LLM_MODEL` labels the configured mock model. `YA_LIVE_CALLING_ENABLED` accepts `false`. |
| `YA_API_PROXY` | Vite’s API proxy target. Defaults to `http://127.0.0.1:8000`, with the Compose service name used inside Docker. |
| `YA_TEST_MIGRATION_DATABASE_URL`, `YA_TEST_REDIS_URL` | Dedicated local test service inputs. |
| `YA_E2E_BASE_URL`, `YA_E2E_ORGANIZATION`, `YA_E2E_EMAIL`, `YA_E2E_PASSWORD` | Browser test target and synthetic account. The default target is the loopback dashboard. |
| `YA_E2E_BROWSER_EXECUTABLE` | Optional path to an existing Chromium-compatible executable for local browser tests. |
| `YA_KNOWLEDGE_MODEL_DIR`, `YA_KNOWLEDGE_MODEL_FAMILY` | Backend model directory and model family override. Defaults to the pinned E5-small model in the local mount or workspace. |
| `YA_KNOWLEDGE_CA_FILE` | Optional approved PEM issuer bundle used by the official website crawler. |

[Architecture](docs/ARCHITECTURE.md) · [Database schema](docs/DATABASE_SCHEMA.md) · [Security](docs/SECURITY.md) · [Roadmap](docs/DEVELOPMENT_ROADMAP.md)

## Voice Playground

For telephone simulations, use the loopback dashboard, select an existing agent, and use **Create synthetic contacts** in Telephony Playground. After a simulated answer, select **Connect simulated audio**, then enter `Yes` to accept the AI disclosure and continue. Call History shows the timeline and pending requests. An administrator can export up to 1,000 masked records. The simulator works without Plivo credentials or an embedding installation.

After sign-in as an administrator or operator, open **Voice Playground** and select a language and voice. **Start conversation** requests microphone access. **Start with simulated input** uses a typed fixture with selectable simulated language and exercises the same session and playback pipeline. The microphone path in mock mode produces a fixed sample transcript. Playback uses diagnostic tones, and the UI identifies mock sessions. Use Chrome or Edge at the loopback dashboard URL for local tests.

See [Voice engine setup, privacy, and evaluation](docs/VOICE_ENGINE.md) for live-mode opt-in, rates, provider credentials and test methodology.

The browser defaults to mock speech. In the authorized Sarvam pilot, `LLM_PROVIDER=mock` selects local grounded dialogue. An explicit `LLM_PROVIDER=sarvam` enables the optional bounded planner. Coforge stays disabled. See the [pilot setup guide](docs/LIVE_VOICE_PILOT.md) for keys, budget authorization, and verification.
