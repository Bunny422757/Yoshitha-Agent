# Call lifecycle

1. An administrator selects a synthetic contact, an existing agent, direction and language in Telephony Playground. The API validates the contact and the category-specific grant, suppression, configured India-hours window, idempotency key, workspace budget and current active-contact reservation.
2. One transaction creates the direct call job, base session, telephone call, timeline records and audit entry. A duplicate idempotency key returns the existing call when its attributes match. Mismatched reuse returns a conflict.
3. Redis and the worker enforce attempt and active-call ceilings. The worker rechecks the administrator and current eligibility before dispatch. Mock dispatch returns a stable reference. Pending work remains recoverable from the database when Redis is interrupted.
4. Ringing may lead to answered, busy, unanswered, rejected, cancelled or failed. An authorized media handshake moves an answered call to connected, then in progress. Hold and transfer are separate simulated states. A mock transfer requires a recorded and confirmed human assistance request.
5. The assistant identifies itself as AI and asks whether the customer wants to continue. It retains language, dialogue and project context for this call. Confirmed requests create durable pending handoffs. The assistant reports only that the request was recorded. Neither a booked site visit nor a completed callback is inferred. An explicit opt-out is written to suppression before the assistant acknowledges it.
6. Terminal outcomes persist timestamps, duration, known request, reason and itemized simulated usage. Every usage key is unique per session and unit. Delayed and duplicate lifecycle events are ignored and cannot reopen a terminal call. The worker or WebSocket finalizer releases leases.

## States

```text
created → queued → initiated → ringing → answered → connected → in progress
in progress ↔ on hold / transferring
terminal → completed, unanswered, busy, rejected, cancelled, failed
```

The transition graph permits a provider to answer before a ringing event. Invalid transitions are visible in the timeline as ignored. Event keys deduplicate repeated events. A terminal row lock fences billing against media teardown and administrative cancellation.

## Outcomes and handoff

Supported dispositions include interested, not interested, qualified lead, callback requested, site visit requested, human assistance requested, information unavailable, unanswered, busy, wrong number, do not contact and failed. Staff can acknowledge or dismiss a pending request. Acknowledgment records staff review and conveys no reservation or external action. Staff can use the explicit outcome endpoint for customer-confirmed simulation input, and selected explicit voice requests use the same durable outcome path.

The simulator prices the observed connected duration with Decimal arithmetic and rounds the telephony leg to the configured pulse. It records streaming, infrastructure, connection fees, STT seconds, TTS characters and any LLM tokens or estimates reported by the mock voice engine. Actual provider charges are ₹0 in every simulation. The configured default rate card is synthetic.
