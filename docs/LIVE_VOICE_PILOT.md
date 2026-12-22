# Authorized Sarvam browser voice pilot

The local application starts in mock mode without credentials. Live mode is restricted to a loopback installation, one explicitly named pilot workspace, its administrators, and one concurrent pilot session. Each participant must confirm that they will use synthetic or authorized pilot speech before the browser requests microphone access. The telephone simulator uses an independent mock speech configuration. Coforge activation fails application startup.

## Windows and Docker setup

1. Start the mock stack using the [local setup](../README.md#start-on-windows-with-docker-desktop). Bootstrap a synthetic administrator and sign in locally.
2. Obtain an API key in the approved Sarvam account after securing explicit authorization for paid usage and the pilot cap. Check endpoint access, account credit, service pricing including automatic language detection and taxes, retention terms, and any network allowlisting. If Windows or your container uses an inspected corporate network, use the approved machine or container trust store. Both transports verify TLS and reject redirects. [Sarvam developer quickstart](https://docs.sarvam.ai/api/getting-started/quickstart) · [Sarvam pricing](https://www.sarvam.ai/api-pricing)
3. From the repository root run `git check-ignore .voice.env`, then `notepad .voice.env`. Set the values below in the ignored file. Replace every `<…>` field. Enter secrets directly in the file or approved secret manager. Keep provider values out of frontend environment files, command arguments and source control.

```dotenv
COFORGE_ENABLED=false
LLM_PROVIDER=mock
YA_PHONE_PROVIDER=mock
YA_PHONE_LIVE_ENABLED=false
YA_VOICE_MODE=live
YA_VOICE_SARVAM_KEY=<approved backend subscription key>
YA_VOICE_PILOT_WORKSPACE=<synthetic workspace slug>
YA_VOICE_PILOT_ID=<unique identifier for this authorization>
YA_VOICE_PILOT_BUDGET_INR=<total authorized estimated API budget>
YA_VOICE_SESSION_BUDGET_INR=<authorized allowance per session>
YA_VOICE_STT_INR_PER_MINUTE=<account STT rate including applicable surcharges>
YA_VOICE_TTS_INR_PER_THOUSAND=<account TTS rate>
YA_VOICE_DURATION_SECONDS=180
YA_VOICE_CACHE_STANDARD_GREETINGS=false
```

The shared key can be replaced by distinct `YA_VOICE_STT_KEY`, `YA_VOICE_TTS_KEY` and optionally `YA_VOICE_LLM_KEY`. A configured service-specific key takes precedence. To add optional generative planning in a separate approved test, set `LLM_PROVIDER=sarvam`, `YA_VOICE_LLM_MODEL=sarvam-105b-conversations` and both `YA_VOICE_LLM_INPUT_INR_PER_MILLION` and `YA_VOICE_LLM_OUTPUT_INR_PER_MILLION` to the rates verified in the account. `YA_VOICE_INFRA_INR_PER_MINUTE` adds a separately supplied infrastructure estimate. Set `YA_VOICE_PRONUNCIATION_DICTIONARY` only to a reviewed Sarvam dictionary ID.

From the repository root in PowerShell, recreate the Docker backend to load the ignored file. Rebuild the images first if they predate Phase 4.1.

```powershell
docker compose up --build -d --wait
docker compose up -d --force-recreate --wait backend
Invoke-RestMethod http://127.0.0.1:8000/health/ready
Start-Process http://127.0.0.1:5173/#voice
```

If an approved inspection CA is trusted by Windows but absent from the Docker image, mount its PEM read-only and set `YA_VOICE_SARVAM_CA_FILE` to the path inside the container. Both Sarvam transports add that CA to normal certificate validation. Use a local Compose override and store the approved PEM in the ignored `.local` directory.

```yaml
services:
  backend:
    environment:
      YA_VOICE_SARVAM_CA_FILE: /run/secrets/sarvam_ca
    secrets: [sarvam_ca]
secrets:
  sarvam_ca:
    file: .local/dependency-ca.pem
```

For example, save the override as `.local/compose.sarvam-ca.yaml` and run `docker compose -f compose.yaml -f .local/compose.sarvam-ca.yaml up -d --force-recreate --wait backend`. If your local stack already mounts the approved PEM for knowledge ingestion, use that existing mounted path in `YA_VOICE_SARVAM_CA_FILE`.

For a Windows host backend, run the following from the repository root after the [native setup](../README.md#native-windows-api-and-frontend) and start or keep the frontend running on port 5173 as described there. Restart the native backend whenever the ignored file changes.

```powershell
. ./scripts/use-local-services.ps1
Set-Location backend
Remove-Item Env:YA_MIGRATION_DATABASE_URL
uv run --no-sync uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000 --loop app.database:selector_loop_factory --no-access-log --no-proxy-headers --ws websockets --ws-max-size 4096 --ws-max-queue 16 --ws-per-message-deflate false
```

Sign in as the named workspace’s admin. Verify that Voice Playground identifies the live pilot and the chosen speech models. Availability means that configuration passed local checks. The first authorized session validates account access. Select a voice, confirm the pilot consent, and start with a short synthetic greeting and a single multilingual query. End the session and reconcile the usage before continuing. To stop the pilot, set `YA_VOICE_MODE=mock` and `LLM_PROVIDER=mock` in the ignored file, then recreate the backend. Keep the pilot ID attached to its original authorization. Creating a new ID opens a new spending envelope.

## Usage and cost

The database reserves the full session allowance before the first provider request. It serializes reservations for that workspace and pilot ID and records them in an audited, tenant-scoped ledger. Unused allowance stays reserved. The runtime estimates STT in whole seconds with a one-second minimum per request, reserves TTS per submitted character and bounds LLM token costs before inference. A limit stops further requests. Provider-reported STT seconds and LLM tokens are displayed when available. The estimate includes reservations for failed and cancelled requests, which can still incur charges. Actual charges require account reconciliation. Use an account-level credit cap and verify the quote including automatic language-detection uplift, taxes and account rounding. [Speech-to-text billing FAQ](https://docs.sarvam.ai/api/speech-to-text/faq) · [Sarvam pricing](https://www.sarvam.ai/api-pricing)

For a hypothetical browser minute with 25 billed STT seconds, 240 TTS characters, and 400 input plus 20 output tokens, the published base-rate estimate is about ₹0.69 at ₹0.49 per STT minute, ₹2 per 1,000 TTS characters, and ₹10/₹25 per million input/output tokens. It excludes account uplifts, retries, taxes and infrastructure. At an illustrative ₹0.10 infrastructure cost per minute the browser estimate is about ₹0.79. Project telephone cost separately using provisioned carrier rates, per-call pulse rounding, audio streaming charges and measured connected duration. The ₹2–₹3 selling price and ₹2.20 cost target require measured telephone economics. [Sarvam API pricing](https://www.sarvam.ai/api-pricing) · [Token Factory pricing](https://docs.sarvam.ai/api/getting-started/pricing)

## Live evaluation after authorization

Start with one session and a three-turn smoke test. Check provider usage for the opening synthesis, one user turn per language, and a controlled interruption. Review charges before authorizing a further envelope. Advance to the [local multilingual utterance set](../evaluations/voice/utterances.json) and the [Phase 4.1 conversation script](../evaluations/voice/pilot-turns.md) using native speakers from Telangana and Andhra Pradesh for Telugu. Include a native Hindi speaker and a fluent Indian English speaker. Use independently reviewed expected responses and consented or synthetic, licensed recordings. Keep source audio outside the repository.

- Score word error rate per language and character error rate where tokenization is ambiguous. Report number, measurement, name and location accuracy separately. Score code-mixed spans, explicit switching, and false switches during English loanwords.
- Rate clarity, pacing, pronunciation and naturalness from 1–5 in randomized, volume-matched comparisons. Have at least three reviewers listen to each persona on the same short lines. Log regional pronunciation concerns and compare speaker ratings before choosing defaults.
- Record the provider, voice persona, source accent, language/code mix, noise level, turn outcome, grounding citations, stage timings, provider-reported usage and account invoice line. Use a 20-turn session to evaluate context and repetitive speech. Zero unsupported critical claims is required.
- Use local synchronized loopback audio and independent annotations of speech onset, speech end, first audible answer, and playback stop. Separate warm and cold sessions and report sample sizes, median and P95. Browser onset and cutoff counters are software estimates. Compare with 1.5 s median, 2.5 s P95, 250 ms interruption and 4/5 naturalness targets.
- Measure RAG-only and optional planner turns separately. Compare tested chat candidates on the same transcripts in randomized order and report time to first token, total time, token use, errors, and correct action/evidence adherence. Escalate spending and concurrency only after measured consumption and stable performance.

Review each authorized data processor’s terms, processing region, retention and caching before an evaluation with participant speech. The browser pilot does not persist raw microphone frames. The optional planner receives a bounded, redacted context. Only reviewed standard greetings can be sent with the provider cache flag. Leave caching disabled until permitted by the account terms. [Sarvam privacy policy](https://www.sarvam.ai/privacy-policy)
