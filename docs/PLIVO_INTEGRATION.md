# Plivo integration

## Implemented contract

- Outbound creation uses the documented account-scoped Voice Call resource, E.164 input, a single destination and explicit answer, ring and hangup callbacks. The isolated adapter validates the receipt and uses asynchronous HTTP with redirects disabled and bounded requests. It makes no automatic retry after a timeout or malformed receipt. A future operator must reconcile an ambiguous receipt before retrying. [Plivo Voice Calls API](https://www.plivo.com/docs/voice/api/calls)
- The PlivoXML builder selects inbound audio on a bidirectional `Stream`, using `audio/x-mulaw;rate=8000` and an explicit timeout. The media adapter implements `start`, `media`, `playAudio`, `checkpoint`, `playedStream` and `clearAudio` for this profile. Other documented profiles require separate interoperability testing. [Stream XML](https://www.plivo.com/docs/voice/xml/audio-streaming), [Media protocol](https://www.plivo.com/docs/voice-agents/audio-streaming/concepts/audio-streaming-reference)
- The bounded callback authenticator verifies V3 signatures using the externally configured canonical URL and account Auth Token, then consumes a one-day nonce in Redis. It rejects duplicate POST fields, missing credentials and invalid signatures. Authenticated HTTP event routing and live media assembly remain gated for an authorized release. [Plivo signature verification](https://www.plivo.com/docs/voice/concepts/signature-validation)

## Activation prerequisites

The app rejects a live telephony provider or a live telephony activation flag in Phase 4. Credentials alone leave the app in mock mode. Live speech and telephone activation are independent. The telephone simulator always uses mock speech and mock planning. Coforge remains disabled.

| Backend configuration | Purpose |
| --- | --- |
| `YA_PHONE_PROVIDER`, `YA_PHONE_LIVE_ENABLED`, `YA_PHONE_DISABLED` | Phase 4 mode and emergency simulation stop |
| `YA_PHONE_PLIVO_AUTH_ID`, `YA_PHONE_PLIVO_AUTH_TOKEN`, `YA_PHONE_CALLER_ID` | Future approved provider identity, backend credential and rented caller ID |
| `YA_PHONE_WEBHOOK_BASE`, `YA_PHONE_MEDIA_URL` | Future externally configured HTTPS webhook origin and WSS media endpoint |
| `YA_PHONE_ORG_ACTIVE`, `YA_PHONE_GLOBAL_ACTIVE` | Workspace and global active-call ceilings |
| `YA_PHONE_ORG_ATTEMPTS_HOUR`, `YA_PHONE_PROVIDER_ATTEMPTS_HOUR`, `YA_PHONE_PROVIDER_ATTEMPTS_SECOND` | Rolling attempt limits |
| `YA_PHONE_PERMITTED_START`, `YA_PHONE_PERMITTED_END` | Simulated outbound hours in India Standard Time |
| `YA_PHONE_CALL_SECONDS`, `YA_PHONE_QUEUE_SECONDS` | Connected and queued deadlines |
| `YA_PHONE_DAILY_BUDGET_INR`, `YA_PHONE_VOICE_RESERVE_INR` | Daily simulated spending ceiling and voice reservation per call |
| `YA_PHONE_PULSE_SECONDS`, `YA_PHONE_PHONE_INR_PER_MINUTE`, `YA_PHONE_MEDIA_INR_PER_MINUTE`, `YA_PHONE_INFRASTRUCTURE_INR_PER_MINUTE`, `YA_PHONE_CONNECTION_FEE_INR` | Synthetic rate card |
| `YA_PHONE_RETAIN_TRANSCRIPTS` | Optional text capture for administrator review |

Use backend-only secret storage for the Auth ID and token, approved rented caller ID, configured HTTPS webhook origin, and the provisioned WSS media endpoint. Resolve callback correlation, restart recovery and nonce storage before exposing ingress. Confirm webhook canonicalization behind the production proxy, duration and callback values, stream checkpoint behavior and actual per-pulse charges with Plivo in a separately authorized pilot. Maintain public TLS certificate verification.

For the Indian deployment, determine the correct commercial category and permitted calling windows with the access provider. Confirm principal entity and any required telemarketer registration, DLT/voice consent and preference records, automated calling declarations, and the number series for that category. TRAI specifies the 140 series for promotional calls and has published a 1601 allocation direction for service/transactional voice in sectors outside BFSI and government. The access provider should confirm applicability and active provisioning for Yoshitha’s use case. [TRAI second amendment](https://www.trai.gov.in/sites/default/files/2025-02/Regulation_12022025.pdf), [TRAI 1601 direction](https://trai.gov.in/direction-allocation-and-operationalization-1601-numbering-series-service-and-transactional-voice)

Plivo requires an India data-region organization, approved KYC and an eligible Plivo-rented Indian caller ID for domestic calls. Its KYC guide distinguishes individual and business verification and access to regulated number series. The intended organizational use requires independent confirmation with Plivo. No number was rented and no account credentials were required for verification in this phase. [India KYC](https://docs.plivo.com/docs/numbers/rent-india-numbers), [Indian caller ID requirements](https://docs.plivo.com/docs/numbers)
