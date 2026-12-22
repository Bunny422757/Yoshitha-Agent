# Phase 4.1 implementation report

Phase 4.1 implements the Sarvam browser voice pilot. The current local deployment uses mock speech and simulated telephone calls. There are no configured Sarvam keys, authorized paid provider calls or incurred provider charges. Live speech quality and commercial readiness still require an authorized pilot.

## Architecture

```mermaid
flowchart LR
    B[Browser microphone and AudioWorklet] --> W[Authenticated workspace WebSocket]
    A[Workspace approval and pilot ledger] --> W
    W --> V[Bounded PCM queue and adaptive VAD]
    V --> S[Saaras v4 streaming STT]
    S --> D[Language and conversation state]
    D --> K[Approved RAG and verified facts]
    D --> L[Reviewed local dialogue and deterministic actions]
    D --> P[Optional Sarvam SSE action planner]
    K --> T[Bulbul v4 Flash PCM stream]
    L --> T
    P --> L
    T --> B
    V --> C[Cancel old generation and clear playback]
    C --> T
    C --> B
```

AudioWorklet sends 20 ms mono PCM frames. Saaras emits partial and final code-mixed transcripts and may report billed audio seconds when the utterance stream ends. Two consecutive confident turns can switch the automatic response language. An explicit selection or language request takes precedence. Local dialogue retains bounded history and session preferences. The model may choose from reviewed actions and phrasing variants. It has no tool execution path or authority to create facts. Approved retrieval alone supplies property claims and citations. Missing evidence triggers a localized abstention. The browser cannot book callbacks or appointments.

Each utterance opens its own Saaras connection, so it can recover on a later turn after a transient transport error. At barge-in the server advances a generation and cancels obsolete LLM and speech streams. The browser stops scheduled audio on the clear event and rejects PCM carrying an old generation. Bulbul uses pooled HTTP streaming with initial audio playback before the entire reply is downloaded. The selected persona stays fixed throughout a session. [Saaras streaming reference](https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/realtime-streaming) · [Bulbul HTTP streaming reference](https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/streaming-api/http-stream) · [Sarvam chat streaming contract](https://docs.sarvam.ai/api-reference/chat/chat-completions-v2)

## Speech and conversation models

| Role | Initial candidate | Evidence and status |
| --- | --- | --- |
| STT | `saaras:v4` realtime, fast streaming, auto language with Codemix mode | Protocol and 8 kHz/16 kHz fixtures. Hindi, Telugu and English accents, real word error rates, mixed speech, noise and entity accuracy await live evaluation |
| TTS | `bulbul:v4-flash`, linear PCM at 24 kHz for browsers | Streaming and cancellation fixtures. Native speakers still need to rate sound, pronunciation and pacing |
| Telugu personas | `pooja_te_conversation` and `kavitha_te_conversation` | Initial shortlist |
| Hindi persona | `aparna_hi_customer` | Initial shortlist |
| Indian English and Hindi–English personas | `simran_en_customer` and `simran_enhi_customer` | Initial shortlist |

The app normalizes Telugu and Hindi measurement and currency units, preserves amounts and proper nouns, and enables Bulbul preprocessing for dates and numbers. The optional pronunciation dictionary requires reviewed entries. Voice recommendations are from the documented roster. Actual language and speaker fit remain open. [Bulbul persona and normalization guidance](https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/best-practices)

| Conversation option | Public tariff in INR per million input/output tokens | Applicability |
| --- | ---: | --- |
| Local approved RAG and deterministic replies | ₹0 external chat | Default for the authorized voice pilot. Best for verified facts, disclosure, common replies and abstention |
| `sarvam-105b-conversations` | ₹10 / ₹25 | Provisional hosted planner. Streaming SSE, commercial-friendly Apache-2.0 weights, conversational Indic native-script, Romanized and code-mixed specialization according to the model card. Introduction rates expire at the end of 2026 |
| `gemma4` 31B | ₹35 / ₹90 | Streaming hosted comparator, Apache-2.0 weights. General multilingual model |
| `qwen38-27b` | ₹18 / ₹230 | Streaming hosted comparator with reasoning off. Review upstream and account terms before a commercial choice |
| Local Qwen3-4B | ₹0 external chat, compute cost separate | Apache-2.0 small model candidate. Requires local inference capacity, memory and Indic quality benchmarks |

Latency, instruction following, grounded action quality and account concurrency remain unmeasured for hosted and self-hosted candidates. The provisional Sarvam choice is driven by documented Indic dialogue support and introductory unit price. Published pay-as-you-go limits are 60 chat requests per minute for Sarvam 105B and 50 for the two hosted comparators. A production concurrency estimate needs account-specific STT, TTS and chat limits together. [Sarvam rate limits](https://docs.sarvam.ai/api/getting-started/rate-limits) · [Sarvam pricing](https://docs.sarvam.ai/api/getting-started/pricing) · [Sarvam 105B card](https://docs.sarvam.ai/api/token-factory/models/sarvam-105b) · [Gemma 4 license](https://gemma.ai/resources/apache-2/) · [Qwen 3.8 card](https://docs.sarvam.ai/api/token-factory/models/qwen-3-8-27b) · [Local Qwen3-4B card](https://huggingface.co/Qwen/Qwen3-4B)

## Verification and measurements

All 103 backend tests passed, including Phase 1–4 regressions, real local PostgreSQL and Redis integration, and network-free Sarvam fixtures. The frontend build, three Vitest checks and six Playwright checks passed. The Docker API returned readiness for PostgreSQL and Redis, and the dashboard returned HTTP 200 over loopback.

| Offline measure | Result |
| --- | --- |
| Browser scripted turns | 20 consecutive simulated turns, including Telugu, Hindi and English switching and unverified-price questions |
| Estimated browser playback onset | 91.5 ms median and 153 ms P95 across 20 scripted diagnostic-tone turns, using nearest-rank P95 |
| AudioWorklet through VAD and interruption | One synthetic PCM trial, 548 ms estimated response onset and 107 ms from microphone threshold to the browser playback-stop command |
| Real Sarvam recognition, audible response and interruption | Pending credentials, authorization and recorded live measurements |
| Live recognition quality, accent suitability and speech naturalness | Pending native-listener pilot |
| Charges | ₹0 incurred in this verification. The app records provider usage and reports estimates separately from invoices |

Browser timestamps measure scheduling and local stop commands. Sound-device output and hearing must be measured separately. The 20-turn browser regression uses scripted transcripts. The end-to-end audio regression uses an injected synthetic signal. The offline live layout uses a stubbed options response. [Pilot protocol and cost example](LIVE_VOICE_PILOT.md) · [20-turn evaluation script](../evaluations/voice/pilot-turns.md)

Playwright saves screenshots and timing samples to the absolute directory assigned to `YA_E2E_VOICE_EVIDENCE`. The evidence from this run is in the ignored local `voice-evidence/phase41` directory. It includes mock desktop and mobile screenshots and the labeled offline pilot layout.

### Backpressure and throughput

The Phase 4 loopback evidence points to synchronized bursts, dispatch queueing and media backpressure. A 50-call burst completed 13 of 50. The paced 50-session run completed all sessions in 37.04 s and reported queue P95 of 14.39 s and interruption P95 of 217.61 ms. Phase 4.1 isolates live browser overruns by cancelling the backed-up recognition turn. It caps TTS playback lead at 1.5 s and rejects stale generations. Configured telephone concurrency is unchanged. Production scale verification requires replay of the synchronized and paced profiles with provider account limits and comparison of queue, conversion, provider and playback timings. [Phase 4 benchmarks](TELEPHONY_EVALUATION.md)

The Phase 4.1 loopback rerun used the default workspace limit and a two-second dialogue stagger after all calls reached the connection barrier. The related virtual-clock workload started 300 attempts during the hour with 201 answered and a peak of 10 active calls. Virtual queue P95 was 4 s, and virtual maximum queue delay was 27 s. The virtual workload excludes HTTP and media.

| Paced mock sessions | Completed | Wave duration | Queue P95 | First server media P95 | Socket interruption P95 | G.711 decode P95 per frame |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 5 | 5 | 6.65 s | 123.08 ms | 41.80 ms | 67.56 ms | 0.15 ms |
| 10 | 10 | 7.86 s | 729.41 ms | 43.02 ms | 77.02 ms | 0.11 ms |

The benchmark client consumed 1.39 CPU seconds and peaked at 75.6 MiB resident memory. Server resource measurements and a new 25- or 50-session run are outside this rerun.

## Security and deployment

- Cookie and origin authorization remain in force. A live browser session additionally verifies admin role, workspace membership, loopback configuration, explicit pilot consent, and a budget reservation.
- The session and total-pilot caps are estimate-based. The ledger uses existing PostgreSQL tenant isolation, an atomic transaction and audited reservations. Redis bounds concurrency and pauses admissions after credential, rate or quota failures. Provider keys remain on the backend.
- TLS certificate and hostname verification are enabled on both provider transports. Redirects are rejected, requests have bounded deadlines and audio paths do not write raw microphone data to disk. Passwords, raw provider errors and provider keys stay out of the frontend.
- Telephone mode remains simulated. The 8 kHz PCM contract was exercised offline. Plivo approval still requires an authorized test window, India account/KYC, approved caller ID, signed webhook and media ingress wiring, consent and number-series verification, and actual media/usage reconciliation. [Plivo integration prerequisites](PLIVO_INTEGRATION.md) · [Plivo media protocol](https://www.plivo.com/docs/voice-agents/audio-streaming/concepts/audio-streaming-reference)

Run the [Windows or Docker setup](../README.md) and open the dashboard locally. The [authorized pilot setup](LIVE_VOICE_PILOT.md#windows-and-docker-setup) explains exact credentials, rates, budget configuration and when to enable live mode. After the browser pilot, the next milestone is actual voice and billing evidence before a separately authorized Plivo trial. The latency, voice-quality, throughput and commercial targets remain open until measured.

## Files

- Backend application, Sarvam adapters, voice state machine, usage accounting, local dialogue, pronunciation processing and pilot admission changed in `backend/app/main.py` and `backend/app/voice/`. The pilot reuses the existing usage ledger and tenant policies. There is no database schema change.
- Voice Playground and styles changed in `frontend/src/voice/`. Offline protocol and tenant integration coverage is in `backend/tests/test_live_voice.py` and `backend/tests/test_integration.py`. Playwright coverage is in `frontend/e2e/voice.spec.ts`.
- Setup and reporting changed in `.env.example`, `README.md`, `docs/VOICE_ENGINE.md`, `docs/COFORGE_LLM.md`, `docs/LIVE_VOICE_PILOT.md` and this report. The scripted reviewer scenario is in `evaluations/voice/pilot-turns.md`.
