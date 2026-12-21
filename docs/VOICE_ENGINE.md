# Browser voice engine

## Pipeline

```mermaid
flowchart LR
    A[Browser microphone with echo cancellation] --> B[AudioWorklet downsampling and 20 ms mono PCM]
    B --> C[Same-origin authenticated WebSocket]
    C --> D[Bounded frame queue and adaptive VAD]
    D --> E[Per-utterance streaming Saaras or simulated STT]
    E --> F[Language preference and bounded dialogue state]
    F --> G[Coforge or Sarvam chat action classifier or mock]
    G --> H[Reviewed localized phrasing and streaming Bulbul or diagnostic tones]
    H --> I[Generation-tagged PCM and Web Audio playback]
    D -->|Confirmed speech onset| J[Stop playback and cancel stale generation]
    J --> I
```

An input task validates bounded PCM and control messages. A separate audio task applies adaptive RMS, speech-band zero crossings, consecutive voiced-frame gating and 160 ms pre-roll. The baseline ends an utterance after 400 ms of quiet, with a 15-second input cap. The gate requires 60 ms of speech while listening or 80 ms during playback. The browser asks for echo cancellation and noise suppression. This lightweight baseline was evaluated on controlled synthetic signals. Real echo, wideband noise, distant microphones and hesitation patterns require additional field evaluation.

`GET /api/v1/voice/options` returns the allowed languages, voice labels and mode. `WS /api/v1/voice/session` expects a JSON `start` message with `language` and `voice`. The `ready` event advertises sample rates. Input binary frames contain 20 ms of raw signed little-endian 16-bit mono PCM. Output binary frames start with a four-byte little-endian generation number, followed by PCM. JSON events carry transcripts, lifecycle changes, interruption notices, timing, and usage. The browser acknowledges playback completion with `played` for the matching generation. `ping`/`pong`, `mute`/`unmute` and `end` are control messages. Only mock mode accepts `mock_turn`.

Each utterance opens a separate STT WebSocket once VAD confirms speech. It sends pre-roll and ongoing PCM while streaming partial transcripts. A final transcript schedules response generation without waiting for the STT accounting event. The adapter uses manual turn boundaries, code-mixed mode and Indian real estate keyterms. Provider connections, payloads, sends and queues are bounded. On a failed utterance the customer can retry in place. After a browser network disconnect the UI offers a fresh session. It never replays microphone audio or moves transcripts to another connection. [Saaras Realtime protocol](https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/realtime-streaming)

The dialogue manager starts in Telugu. A fixed selection persists until the customer explicitly requests a switch. In auto mode, two consecutive nontrivial final utterances with confidence at least 0.80 can update the preference. A short foreign word, a partial, or one low-confidence utterance cannot change the language. The last eight sanitized messages and bounded preference indicators stay in the owning server connection. The model sees only a short action-classification prompt and bounded context. Its output must exactly match an allowed action. The application renders reviewed local-language questions and replies, avoiding unverified listings, pricing, approvals, legal claims and returns. Sensitive requests and stop requests can bypass the model. Site visits and callback replies describe next steps, with no booking or dial-out action. [Yoshitha Infra business context](https://www.yoshithainfra.in/about-us.html)

The Sarvam LLM returns incremental SSE chunks. The Coforge adapter uses a completed JSON response. Both feed the same bounded action classifier, and the engine streams approved phrases to the browser as soon as the action is available. The text stays in its original language and Bulbul receives the target language, pace and selected stock persona. Enable an approved pronunciation dictionary by ID. Longer reviewed responses can be split at sentence boundaries. Action classification trades free-form dialogue for factual control and makes native-speaker evaluation essential before customer use. [Coforge configuration](COFORGE_LLM.md) · [Sarvam Chat Completion V2](https://docs.sarvam.ai/api-reference/chat/chat-completions-v2) · [Bulbul HTTP streaming](https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/streaming-api/http-stream)

Interruption increments the generation, cancels the prior provider task, and sends an interrupt event before waiting for upstream cancellation. The browser stops all scheduled sources and rejects old-generation audio. It recognizes initialization, listening, processing, speaking, waiting, interruption, escalation, recovery and completion. Local playback timing uses Web Audio’s output clock when available. Playback cancellation timing measures estimated microphone onset to JavaScript stopping all scheduled sources. Device-level audibility requires an acoustic loopback test. [Browser AudioWorklet](https://developer.mozilla.org/en-US/docs/Web/API/AudioWorklet)

## Configure local or live providers

Use the Windows and Docker commands in [README](../README.md). Mock mode needs no voice configuration. The account must have the administrator or operator role. Use `http://127.0.0.1:5173/#voice` locally. On non-loopback hosts browsers require HTTPS for microphone access.

Live validation requires explicit authorization and account credentials. Obtain a subscription key from [Sarvam key management](https://indus.sarvam.ai/key-management), verify the account has access to all three endpoints, and create an ignored root `.voice.env` file on the backend host. For Docker, recreate the backend after editing the file. Native Windows loads the same file when launched from `backend/`. Keep the values out of client-side `VITE_*` variables, terminal transcripts and screenshots. [Sarvam authentication](https://docs.sarvam.ai/api-reference/authentication)

| Variable | Behavior |
| --- | --- |
| `YA_VOICE_MODE` | `mock` by default. `live` enables external processing for the active providers and requires their credentials and positive pricing inputs. |
| `LLM_PROVIDER`, `COFORGE_ENABLED` | Defaults to `mock` and `false`. In live speech mode, mock conversation planning requires only the speech provider credentials and rates. Select `sarvam` explicitly for live Sarvam conversation planning. Coforge requires both its provider selection and `COFORGE_ENABLED=true`. |
| `YA_VOICE_STT_KEY`, `YA_VOICE_TTS_KEY`, `YA_VOICE_LLM_KEY` | Sarvam subscription keys. STT and TTS keys are required for live speech. The LLM key applies when the Sarvam LLM is selected. |
| `YA_VOICE_STT_MODEL`, `YA_VOICE_TTS_MODEL` | Defaults to `saaras:v4` and `bulbul:v4-flash`. Configuration validates these supported integration targets. |
| `YA_VOICE_LLM_MODEL` | Sarvam Chat V2 model ID. Default `sarvam-105b-conversations`. Confirm comparative quality, latency and tariff before changing. |
| `YA_VOICE_LANGUAGES`, `YA_VOICE_VOICES` | JSON language list and label-to-stock-persona object. The set must include Telugu. Defaults to Telugu/Hindi/English and two documented stock IDs. |
| `YA_VOICE_PACE`, `YA_VOICE_PRONUNCIATION_DICTIONARY`, `YA_VOICE_CACHE_STANDARD_GREETINGS` | Pace from 0.5 to 2, optional approved dictionary ID, and optional provider cache for fixed greetings. Enable greeting caching only after reviewing account terms. |
| `YA_VOICE_INPUT_RATE`, `YA_VOICE_OUTPUT_RATE` | Defaults to 16 kHz PCM input and 24 kHz PCM output. Saaras supports 8/16 kHz input. Bulbul streaming supports 8/16/22.05/24 kHz PCM output. |
| `YA_VOICE_DURATION_SECONDS`, `YA_VOICE_IDLE_SECONDS`, `YA_VOICE_TURNS` | Defaults to 600 seconds total, 60 inactive seconds, and 35 turns. |
| `YA_VOICE_PROVIDER_TIMEOUT_SECONDS`, `YA_VOICE_RETRIES` | Defaults to 8 seconds and one retry for eligible failures before LLM or TTS output. STT audio is never replayed automatically. |
| `YA_VOICE_STARTS_PER_MINUTE`, `YA_VOICE_CONCURRENT_USER`, `YA_VOICE_CONCURRENT_ORG` | Defaults to five starts per minute, one open session per user and eight per workspace, coordinated atomically across workers by Redis. |
| `YA_VOICE_SESSION_BUDGET_INR` | Default estimated per-session spend ceiling ₹5. Reservations allow for tokens and attempts that may be billed after a cancellation or timeout. |
| `YA_VOICE_STT_INR_PER_MINUTE`, `YA_VOICE_TTS_INR_PER_THOUSAND`, `YA_VOICE_LLM_INPUT_INR_PER_MILLION`, `YA_VOICE_LLM_OUTPUT_INR_PER_MILLION` | Current contract rates. Positive values are required in live mode. Optional in mock mode to simulate cost. |

Sarvam lists pay-as-you-go rates of ₹0.49 per STT minute and ₹2 per 1,000 Bulbul v4 Flash characters on its public pricing page. Verify the selected chat model’s current input and output prices in your Coforge account or Sarvam Token Factory before setting the rates. The in-app estimate uses submitted audio/text, a conservative bound for LLM token costs, and retry reservations. Provider-reported STT seconds and LLM tokens appear separately. Final invoices, account rounding and taxes are outside the estimate. Mock sessions bill ₹0. Browser sessions carry no carrier charges. [Sarvam API pricing](https://www.sarvam.ai/api-pricing) · [Token Factory](https://docs.sarvam.ai/api/token-factory)

## Isolation and data handling

The WebSocket requires the existing secure cookie, a current administrator/operator role and an exact allowed origin. The API rechecks the account during each session. Lease and rate-limit keys are organization-scoped in Redis. PostgreSQL tenant policies and the migration stay unchanged. Session audio and transcripts remain in memory and are discarded server-side at connection end. The visible transcript remains in the browser page until starting a new session or navigating away. The application has no transcript-download endpoint. Logs omit audio, transcript content and provider secrets. Phone-like strings and emails are redacted before finalized text is stored in dialogue history or passed to the LLM. Redaction is heuristic and cannot remove identifying data from input audio.

Live mode sends utterance audio including pre-roll to Saaras, bounded text context to the selected LLM, and reviewed assistant speech text to Bulbul. Confirm retention, caching, training preferences, processing region, consent and deletion obligations against each provider account and agreement before allowing real customer speech. Public privacy terms and enterprise agreements can differ. [Sarvam privacy policy](https://www.sarvam.ai/privacy-policy) · [Coforge setup and verification](COFORGE_LLM.md)

## Evaluation

The [scenario corpus](../evaluations/voice/utterances.json) includes ten utterances in each of four groups, exercised in three acoustic conditions for 30 Telugu, 30 Hindi, 30 English and 30 mixed-language scenarios. It covers synthetic names, measurements and budgets, plus interruptions, quiet frames, noise, unsupported facts, and language changes. Tests use deterministic synthetic waveforms for VAD and supplied text for dialogue. They do not measure speech recognition accuracy, regional accent performance, phonetic fidelity or native-speaker voice naturalness.

Run the backend integration suite using the instructions in [README](../README.md). With the stack in mock mode, run `npm.cmd run test:e2e` in `frontend` with synthetic account credentials. Set `YA_E2E_VOICE_EVIDENCE` to an absolute local directory to capture desktop and mobile screenshots and timing samples. The suite includes a consecutive 20-turn browser conversation and a synthetic microphone signal that passes through the browser AudioWorklet, server VAD, STT simulation and playback cancellation.

### Local verification, 21 December 2026

PostgreSQL and Redis-backed Pytest passed 31 tests. The 120 scripted scenario variants passed. Vitest passed three tests and the TypeScript/Vite build succeeded. Chromium passed three end-to-end tests against Docker, including the Phase 1 workspace regression, a consecutive 20-turn mock conversation, and the microphone pipeline with a synthetic audio source. The desktop and 390 px mobile layouts were captured from the running app.

The 20 scripted turns had a median estimated playback onset of 121.5 ms and nearest-rank P95 of 169 ms from the software turn marker. The separate mock AudioWorklet run measured 546 ms from estimated end of speech to scheduled playback onset and 87 ms from microphone onset to playback cancellation. Its server stage readings were 1 ms for STT after the VAD endpoint, 11 ms for mock LLM selection and 1 ms to the first mock TTS frame. The browser measurement includes the VAD quiet window and playback scheduling. It is a single synthetic-microphone sample without a physical speaker loopback. These results say nothing about live provider latency or naturalness. Incurred API charges were ₹0.

Phase 3 needs authorized live tests and native-speaker recordings with Telangana and Andhra Pradesh representation, measured microphone-to-speaker timing, an approved property corpus with cited and dated facts, retrieval quality and injection testing, and a reviewed staff handoff workflow. Evaluate naturalness, switching, response latency, device echo, and commercial cost independently before any pilot involving customers.
