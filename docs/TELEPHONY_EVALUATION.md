# Telephony evaluation

Two experiments use only mock telephony.

- **Loopback media load** uses real FastAPI requests, PostgreSQL and Redis, authenticated WebSockets, G.711 media, the production voice pipeline, and synthetic agents and contacts. Each wave waits for the requested sockets to reach the same greeting barrier. The benchmark submits consent, an unverified pricing question, and a voiced interruption. It checks stale playback acknowledgments and terminal cleanup. It measures application-level response from finalized speech to first media output and interruption from the first loud customer frame to the clear event. Carrier transport, live STT/TTS and human perception are outside this measurement.
- **Virtual one-hour workload** schedules 300 attempts at 12-second intervals on a virtual clock. It uses 2–34 second ringing and 28–180 second connected durations, with varied answered, busy, unanswered, and rejected calls. With a 50-call cap and the fixed seed, 300 attempts started during the hour. There were 201 answers, 27 busy, 65 unanswered and seven rejected calls. Active calls peaked at 13, including ringing calls. Median and P95 queue delay were zero in this model. Some calls completed after the one-hour arrival window.

## Synchronized loopback results

| Concurrent target | Initial completions | Optimized burst completions | Optimized queue P95 | Optimized response P95 | Optimized interruption P95 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 5 | 5/5 | 5/5 | 401 ms | 187 ms | 75 ms |
| 10 | 10/10 | 10/10 | 1,643 ms | 334 ms | 87 ms |
| 25 | 5/25 | 25/25 | 4,037 ms | 898 ms | 103 ms |
| 50 | 0/50 | 13/50 | 31,345 ms | 1,824 ms | 146 ms |

The table uses successful calls only for latency percentiles. The optimized run added bounded parallel dispatch, lightweight status polling, and moved usage persistence off the playback path. The synchronized 50-call burst remained unstable and its failure rate was 74%. This result exposes queue and media contention under a simultaneous start and speech burst. It cannot establish production capacity or carrier response times.

A subsequent run spread dialogue start over seven seconds while retaining the simultaneous connection barrier. It completed 5/5, 10/10, 25/25 and 47/50 calls. All three failures at 50 were explicit voice audio backpressure rejections. The successful 50-wave calls recorded queue P95 22.92 s, response P95 686 ms, interruption-to-clear P95 165 ms, and G.711 conversion P95 0.14 ms per frame. Docker sampled the backend at up to 233.35% CPU and 541.8 MiB resident memory during this run. CPU percentages above 100 represent use across multiple CPUs. The benchmark client peaked at 80.5 MiB RSS.

## Final 50-session paced run

Moving interruption audit persistence off the playback path and allowing short, bounded input backpressure brought the final paced run to **50 ready and 50 completed media sessions**, with zero failures. All 50 sessions passed the same simultaneous connection barrier, then started their scripted dialogue across seven seconds. The complete wave took 37.04 seconds. The synchronized burst profile was evaluated earlier; the final run establishes capacity for the paced workload.

| Loopback measurement | Median | P95 | Sample count |
| --- | ---: | ---: | ---: |
| Queue to mock dispatch | 2.12 s | 14.39 s | 50 |
| Finalized utterance to first server media | 332.58 ms | 959.04 ms | 150 |
| First loud frame to loopback clear | 124.04 ms | 217.61 ms | 50 |
| Server-side interruption to clear | 59.84 ms | 117.09 ms | 50 |
| G.711 input conversion per frame | 0.03 ms | 0.16 ms | 1,600 |

The maximum loopback interruption sample was 346.68 ms. The backend sampled across the run peaked at 239.12% CPU and 539.3 MiB resident memory. The benchmark client used 5.88 CPU seconds and peaked at 80.3 MiB RSS. Separate application smoke calls reached outbound busy, outbound unanswered and inbound answered, with actual charges of ₹0.

## Retrieval regression

The separate 36-query contact-routing challenge covers English, Telugu, Hindi and Romanized questions, including near-neighbor office-location and commercial questions. The baseline classified 21 of 36 correctly. The Phase 4 rules classified 32 of 36 correctly. Remaining routing errors involved an appointment-related helpline, an inflected Telugu location query, an ambiguous request for a pricing contact, and an inflected Hindi NRI query. The contact-channel rule distinguishes explicit telephone and email requests from location questions, while higher-risk commercial topics retain their evidence rules.

The frozen Phase 3 held-out set reached 100% grounded-answer correctness, project identification and unsupported abstention in the PostgreSQL run. Phase 3 grounded-answer correctness was 98.48%, and mixed and Romanized Recall@5 was 94.12%. Verified evidence wording is preserved. The price and availability fallback templates are localized. No official drafts were approved.

## Reproduce

Use the existing Windows setup and a synthetic administrator. For the loopback pressure test, temporarily configure this backend-only local Compose override and apply it with the usual `docker compose -f … up --build -d --wait` command.

```yaml
services:
  backend:
    environment:
      YA_PHONE_ORG_ACTIVE: "50"
      YA_PHONE_GLOBAL_ACTIVE: "50"
      YA_PHONE_PROVIDER_ATTEMPTS_SECOND: "35"
      YA_PHONE_DAILY_BUDGET_INR: "2000"
```

From `backend`, use the same protected `YA_E2E_ORGANIZATION`, `YA_E2E_EMAIL`, and `YA_E2E_PASSWORD` inputs as the browser tests.

```powershell
uv run --no-sync python -m evaluation.telephone --virtual-only
uv run --no-sync python -m evaluation.telephone --waves 5 10 25 50 --stagger-seconds 7
uv run --no-sync python -m evaluation.telephone --waves 50 --stagger-seconds 7
uv run --no-sync python -m evaluation.application
```

The explicit stagger keeps all sockets connected at the barrier and spreads the start of scripted dialogue. The harness returns a nonzero status for incomplete waves. The prior retrieval baseline is Git revision `9f78eb89bc98abcc3b5aed21b6a24282e9918e44`. Its `app.knowledge.text.classify` function was compared with the Phase 4 function on `backend/evaluation/contact_challenge.tsv`.
