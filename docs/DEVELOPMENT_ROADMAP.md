# Development roadmap

## Phase 1

Local Compose stack, tenant-aware sign-in and authorization, agent configuration, dashboard, durable schema, provider mocks, health endpoints and automated tests. Provider speech quality, commercial rates and carrier throughput are outside the scope of this phase.

## Phase 2 estimate

Allow approximately **4–6 weeks** for a small team with one backend/voice engineer, one full-stack engineer, and shared QA and infrastructure support. This is an engineering estimate for a local or authorized test voice loop. Access to approved test credentials, human-reviewed Telugu and Hindi samples, and Yoshitha Infra content reviewers affects the schedule.

| Workstream | Estimated effort | Acceptance evidence |
| --- | --- | --- |
| Voice playground and orchestration | 1–2 weeks | Browser audio loop, streaming and cancellation, codec and timeout tests, interruption latency traces, deterministic reconnect behavior |
| Sarvam adapters and language evaluation | 1–2 weeks | Telugu-first corpus plus Hindi, English and code-mixed speech. Track recognition accuracy, language switches and first-audio latency. |
| LLM selection and verified retrieval foundation | 1–2 weeks | Compare multilingual models for response quality, latency, and billed units. Establish approved source ingestion, citations, and correct abstention when data is missing or stale. |
| Telephony sandbox contract and usage accounting | 1–2 weeks, overlapping | Signed callback and stream verification, replay tolerance, idempotent records, and cost reconciliation using mock traffic or explicitly authorized test conditions |
| QA and operational readiness | Parallel | Load testing, failure injection, latency percentiles, cost ledger validation, tenant regression and consent review |

Keep live outbound campaigns gated until agreement on consent, suppression, approved calling windows, provider routing and account limits, test recipient authorization, and incident ownership. Give business owners control over dated property facts and appoint a reviewer for Telugu, Hindi and English scripts.

## Target validation

- Run a synthetic call-state workload at 200–300 attempts/hour with representative answer rates, call lengths and overlap. Track peak concurrency, queue age, retry amplification, dropped sessions, latency and failures. Independently verify the provider’s authorized traffic limits and test admission before considering a pilot.
- Measure speech-end to first returned audio and elapsed time to silence after an interruption at p50 and p95 across all three languages and code-mixed samples. Establish acceptance thresholds with Yoshitha Infra from the playground baseline.
- Calculate actual INR per connected minute from telephony charges, provider speech/audio, LLM units, compute and infrastructure, and failed attempts over the same accounting window. Compare against the ₹2.20 ceiling and model gross margin at ₹2, ₹2.50 and ₹3 per minute. A ₹2.20 operating cost would exceed a ₹2 selling price before additional overhead.
- Evaluate whether the model answers from current source records, cites the appropriate material, and declines to guess pricing, availability, approvals, and visit eligibility. Evaluate requests for follow-up and opt-out before exposing scheduled actions.
