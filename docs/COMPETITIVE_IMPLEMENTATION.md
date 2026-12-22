# Yoshitha Agent competitive implementation and release gates

## Public evidence

The supplied report describes captures of public marketing pages and shipped browser bundles. The setup flow records at most a minute, converts it to 16 kHz PCM and sends setup segments to a transcription service before editing. Those segments are unrelated to live telephone turn detection. The report observed references to Smallest AI, Cartesia and Sarvam in browser configuration. The private routing rules, carrier, models, queue, storage and actual performance of Outpero remain unverified. The workflow and pricing below come from public product pages. Yoshitha uses its own React interface, database, service contracts and code. [Outpero homepage](https://outpero.com/) · [Swara](https://outpero.com/questions/what-is-swara-ai) · [Lead intake and webhook documentation](https://outpero.com/ai-voice-agents/features/lead-intake-api-and-integrations)

| Workflow | Outpero public product | Yoshitha local implementation |
| --- | --- | --- |
| Agent setup | Typed or recorded brief, language and voice configuration | Administrator editor records a typed brief, objective and role. Language, persona, pace, project scope, collection preferences, permitted requests, activity and budget affect admission or session policy. Brief text stays reviewable and is excluded from the model prompt |
| Lead intake | Lead POST, distinct asynchronous outcome webhook | Idempotent HTTP 202 receipt, scoped authentication and consent checks. Administrator Playground can enqueue an eligible call to a reserved fictional number. External mode stores receipts for review |
| Batch calling | Scheduled campaigns, calling hours, retries and call outcomes | Scheduled synthetic batches of up to 40 distinct contacts with pause, resume and stop, call windows, spending reservations and simulated outcomes. Spreadsheet intake and callback retries remain pending |
| Conversation actions | Calendar, CRM, WhatsApp and custom tools | Approved evidence retrieval and deterministic, permission-scoped callback, visit and staff requests. Opt-outs always take precedence. Staff can see outcomes in Call History. Calendar reservation and external delivery remain pending |
| Conversation transport | Swara advertises streaming turn-taking and code-switching | Existing full-duplex browser and mock telephone engine. Sarvam STT still opens an utterance stream per turn. Certificate verification, cancellation and generation identifiers remain in place |
| Billing | ₹5 standard and ₹6.80 premium per connected minute, before GST | Tenant-scoped estimates and ₹2 projection with explicit assumptions. Carrier and provider-confirmed billing are pending. [Outpero pricing](https://outpero.com/pricing) |

## Operational data flow

```mermaid
flowchart LR
    A[Workspace administrator] --> P[Agent policy and approved project scope]
    P --> V[Voice Playground]
    P --> I[HTTP 202 lead intake]
    P --> B[Campaign schedule]
    I --> G[Postgres receipt and consent checks]
    B --> G
    G --> Q[Redis simulated dispatch and Postgres recovery]
    Q --> C[Call history and confirmed outcomes]
    V --> K[Approved multilingual RAG and bounded dialogue]
    Q --> K
    C --> U[Usage estimates and financial projection]
```

No draft company documents gain approval from an agent configuration. Location, price, plot availability and legal approval remain tied to the existing knowledge review rules and verified facts. Company website pages remain discovery evidence. [Yoshitha Infra website](https://www.yoshithainfra.in/) · [Knowledge approval](KNOWLEDGE_BASE.md)

## Runtime assessment and voice optimization

React and Vite, FastAPI, PostgreSQL, Redis, and the ONNX E5-small/BM25/pgvector retrieval paths remain in place. The workspace fixture provider in the foundation and the streaming speech fixture in the voice pipeline solve separate test problems. Campaigns and intake share the existing call admission, consent, usage and queue logic. The main loopback bottlenecks observed previously were synchronized dispatch, media backpressure and database recovery delays. Worker slots are configurable with the existing default of six. The carrier limit and production defaults remain gated. [Prior simulation and recovery evidence](TELEPHONY_EVALUATION.md)

The VAD now uses packed frame decoding and computes zero crossings only above the adaptive energy floor. Every state transition, speech frame buffer and voiced flag matched the baseline across 606 synthetic frames at each sample rate. Median process CPU per frame dropped from 180.49 to 51.57 μs at 8 kHz and from 309.41 to 128.92 μs at 16 kHz. These figures measure CPU on this Windows machine. Audible latency, speaker quality and provider round trips require live measurement.

```powershell
git show 93fc303:backend/app/voice/audio.py | Set-Content -LiteralPath .local/vad-before.py -Encoding utf8
Set-Location backend
uv run --no-sync python -m evaluation.vad --baseline ../.local/vad-before.py
```

### Simulated capacity

The existing loopback benchmark used authenticated calls and G.711 media with a seven-second dialogue stagger at the shared connection barrier. Calls were simulated and made no carrier requests.

| Sessions | Completed | Wave time | Dispatch queue P95 | First server media P95 | Socket interruption P95 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 5 | 5 | 12.24 s | 327 ms | 111 ms | 102 ms |
| 10 | 10 | 12.68 s | 589 ms | 55 ms | 317 ms |
| 25 | 25 | 17.10 s | 2.73 s | 92 ms | 77 ms |
| 50 | 50 | 27.76 s | 5.50 s | 581 ms | 216 ms |

The previous paced 50-call result was 37.04 s with 14.39 s queue P95. These are separate runs and the results do not isolate individual causes. At 50, median first server media was 285 ms and median socket interruption was 132 ms. The 10-call interruption tail exceeded 250 ms in this run. Seven backend snapshots observed up to 166.98% CPU and 523.9 MiB resident memory. Independent virtual-clock scheduling started 300 attempts in an hour, including 201 answered calls and a peak of 13 active calls. The virtual clock workload excludes HTTP and media. See the [previous benchmark and reproduction steps](TELEPHONY_EVALUATION.md).

The first synchronized 50-call run reached 49 ready sessions. One HTTP connection closed before readiness and the harness's all-or-nothing barrier left the other 49 waiting until their timeouts. The dialogue stage never began. A fresh synchronized repeat completed 50 of 50 sessions in 30.55 s, with queue P95 of 10.65 s, first server media at 758 ms median and 1,473 ms P95, and socket interruption at 176 ms median and 244 ms P95. Maximum socket interruption was 256 ms. The two runs show sensitivity to admission and synchronization. The test override was removed after each run. The normal local backend passed PostgreSQL and Redis readiness.

## Local workflow and integration boundary

1. Start the [Windows Docker stack](../README.md#start-on-windows-with-docker-desktop). Migration `0004_operations` adds backward-compatible agent and campaign configuration fields and tenant-scoped lead receipts. Existing agents keep their workspace defaults.
2. Create an agent, select **Configure**, then save its approved project scope, voice policy, language and staff actions. Select it in Voice Playground. An explicit provider choice that conflicts with the workspace mode prevents the session from starting.
3. Use **Contacts and Leads** to run the synthetic intake test. Seed contacts in Telephony Playground for a positive consent case. `synthetic_playground` must match the server-side consent record for the reserved phone number. An intake field by itself confers no consent. Open **Campaigns** to select fictional contacts, choose a schedule and start the simulation.
4. For authorized server-to-server intake, inject `YA_LEAD_WEBHOOK_WORKSPACE` and a randomly generated alphanumeric `YA_LEAD_WEBHOOK_KEY` of at least 32 characters into the backend environment. Keep the key out of the website, frontend and Git. POST JSON to `/api/v1/leads/intake` over approved HTTPS with `Authorization: Bearer …`. Use a server-side CRM or your website backend to hold the secret. The route stays disabled until both environment variables are present.
5. Send `name`, `phone_e164`, `agent_id`, `language`, `source` (`website`, `crm`, `landing_page` or `import`), `external_id` and `idempotency_key`. Optional fields are `project_id`, `budget_inr`, `location` and `consent_evidence`. Use a unique stable key for retries, and retain the receipt identifier returned by HTTP 202. The integration response contains a receipt ID, source, external ID and intake status. The administrator test endpoint is the path that supports simulated dispatch. It requires a session, an allowed Origin and a fictional number.
6. View **Usage and Billing** for actual simulated volume and estimates. Adjust duration, speech ratios, answer rate and billing pulse in the projection. Contributions are calculated before fixed expenses and tax. The all-in view adds number rent and the assumed tax rate.

Intake is size-limited and rate-limited. PostgreSQL scopes lead receipts, agents, calls and campaign rows by tenant. Organization-scoped locks and database uniqueness serialize duplicate receipts and contact call reservations. Consent and suppression are checked again at dispatch. The integration route never accepts a client-selected workspace. Billing is read-only, and the calculator writes no ledger entries. Actual delivery of transcripts or customer information to CRM, calendar or WhatsApp remains disabled.

## Provider comparison

| Candidate | Public evidence | Evaluation decision |
| --- | --- | --- |
| Saaras v4 and Bulbul v4 Flash | Realtime STT, TTS streaming and Telugu/Hindi/English personas. Published ₹0.49 per STT minute before applicable uplift and ₹2 per 1,000 TTS characters | Existing controlled browser integration. Sarvam Billing showed 0.00 credits in this run. No scripted or native live calls were submitted. [Model guides](https://docs.sarvam.ai/api/api-guides-tutorials/models) · [Sarvam pricing](https://docs.sarvam.ai/api/getting-started/pricing) |
| Smallest AI Lightning v3.1 | Vendor lists Telugu, Hindi and English, streaming, 8 kHz or higher output, about $0.175 per 10,000 characters, 100 TTS requests/min and 15 concurrent TTS streams | Candidate only. Require an approved key, rate card, commercial processing terms and the same corpus as Sarvam. The Pro voice catalogue is limited to English and Hindi. [Model integration](https://smallest.ai/blog/integrating-smallest-ai-voice-models-with-truefoundry-ai-gateway) · [Pricing](https://smallest.ai/pricing) |
| Cartesia Sonic 3.6 | Vendor lists Telugu, Hindi and English, 8 kHz phone formats and one TTS credit per character. Free includes 20,000 monthly credits. Pro lists $5 for 100,000 monthly credits, three concurrent TTS requests and commercial use | Candidate only. Verify Telugu voice inventory, pronunciation and actual volume economics. [Sonic model and usage](https://www.cartesia.ai/learn/cartesia-sonic) · [Cartesia plans](https://www.cartesia.ai/pricing) |
| Sarvam 105B Conversations | Indic dialogue and a streaming API. Public introductory token rates of ₹10/₹25 per million input/output tokens through end of 2026 | Provisional action planner. Local approved answers continue to handle known topics. Hosted and local alternatives require quality and resource measurements before selection. [Sarvam model](https://docs.sarvam.ai/api/token-factory/models/sarvam-105b) · [Sarvam pricing](https://docs.sarvam.ai/api/getting-started/pricing) |

Use the same [multilingual prompt corpus and listening protocol](LIVE_VOICE_PILOT.md#live-evaluation-after-authorization) for all providers. Compare identical utterances at native audio quality and after G.711 8 kHz encoding. Report native-speaker preferences before selecting a production persona, and provider-confirmed cost before selecting a commercial tier. Catalogue entries for Smallest and Cartesia show candidates. No routing, fallback or customer audio transmission to those providers is available in this build.

## ₹2 economics

The projection uses Decimal arithmetic. Its defaults use 25 billed STT seconds per connected minute, including an illustrative 10% auto-language surcharge in the ₹0.539 STT rate, 240 TTS characters, 400 input tokens, 20 output tokens, ₹0.10 infrastructure, and ₹0.38 per Plivo billed minute. Plivo India advertises 30-second pulses and audio streaming included. A non-zero failed-attempt fee and retry allowance can be entered. Provider taxes, actual rounding, language surcharges and invoice values need reconciliation. [STT billing notes](https://docs.sarvam.ai/api/speech-to-text/faq) · [Plivo India rates](https://www.plivo.com/voice/pricing/in/)

| Example monthly workload | Variable cost per connected minute | Contribution at ₹2 before fixed costs and taxes |
| --- | ---: | ---: |
| 1,000 attempts, 60% answered, 60-second calls | ₹1.19 | 40.55% |
| 1,000 attempts, 25% answered, 31-second calls, 450 TTS characters/min and ₹0.15 per unsuccessful attempt | ₹2.84 | −41.78% |

At the first workload, applying ₹200 monthly number rent and an illustrative 18% tax to modeled costs yields ₹1.80 per connected minute. This shows the effect of fixed cost and volume. The projection alone cannot establish profitability or production capacity. Price and margin gates require provider-confirmed usage, live latency and operational baselines.

## Release gates

Tests passed for 108 backend cases, three frontend unit cases, and six browser cases. PostgreSQL migration upgrade, downgrade and schema checks ran in the regression suite. Integration coverage exercises consent, isolation, provider policy, duplicate intake, authenticated intake, campaign scheduling and stop, existing voice and RAG behavior, and Decimal billing projections.

1. Run the previously authorized ₹5 Sarvam browser pilot after the account has positive credits. Check 20 meaningful turns, actual recognition, voice naturalness, end-of-speech to first audible response, and actual interruption cutoff.
2. Confirm India-region business KYC, principal-entity and applicable telemarketer registration, DLT preferences, verified consent, and the appropriate caller ID with Plivo. The November 2026 TRAI direction expands 1601 service and transactional numbers to specified eligible sectors. Confirm real-estate eligibility with the access provider and confirm the 140-series rules for promotional calls. Code-level consent is additional to carrier requirements. [TRAI sender guidance](https://www.trai.gov.in/advice-to-senders/) · [TRAI November 2026 direction](https://www.trai.gov.in/sites/default/files/2026-11/Direction_27112026.pdf) · [Plivo India calling rules](https://www.plivo.com/docs/voice/concepts/india-calling)
3. Wire authorized Plivo ingress and real-media admission only after the browser pilot and separate authorization. Place trial calls exclusively to approved test numbers. Record carrier capacity, billing pulses and operational failure rates.
4. Complete spoken brief review, spreadsheet intake, campaign retries, cross-call preference recall, transactional calendar reservations, and signed outcome delivery. Set retention periods and approved destinations before enabling live customer operations.
