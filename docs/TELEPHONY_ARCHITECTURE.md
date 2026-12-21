# Telephony architecture

```mermaid
flowchart LR
    UI[Telephony Playground] --> Auth[Workspace authorization and consent]
    Auth --> Job[PostgreSQL call job and reservation]
    Job --> Queue[Redis scheduled queue and active-call limits]
    Queue --> Worker[Async dispatch worker]
    Worker --> Mock[Mock telephony provider]
    Worker --> Events[Monotonic lifecycle and usage ledger]
    Mock --> Media[Authenticated 8 kHz G.711 WebSocket]
    Media --> Voice[VoiceSession VAD, STT and barge-in]
    Voice --> RAG[Approved tenant evidence and fact store]
    Voice --> Playback[Resampled G.711 playback and clear]
    Voice --> Handoff[Confirmed request and staff queue]
    Plivo[Plivo contract adapter] -. future authorized access .-> Worker
```

PostgreSQL remains the authority for queued jobs, call status and billing. Revision `0003_telephony` adds `telephone_calls`, `telephone_events` and `telephone_handoffs`. The existing jobs, sessions, leads, consent, suppression, transcripts and usage tables remain in use. Manual jobs may omit a campaign. Phase 4 uses the new synthetic-contact marker and requires the reserved fictional number range. Existing contacts retain their prior status.

Redis schedules due items and limits workspace concurrency, global concurrency, rolling hourly attempts and provider starts per second. Lua reserves the limits atomically. The worker claims due items, takes a PostgreSQL row lock, and rechecks the current state and eligibility. Database due times support recovery of lost wakeups. On cache recovery, PostgreSQL restores recent attempted calls and active reservations before dispatch can resume. A task can end while its queue marker is being repaired. Any excess reconstructed reservation expires at its lease deadline. Running API replicas must share the same database, Redis namespace and admission settings.

Each answered call has one authorized media connection with its own engine, dialogue, retrieval context and audio queues. The same engine runs browser and telephone sessions. The telephone adapter accepts base64 G.711 μ-law at 8 kHz, converts to PCM for the 20 ms detector/STT path, and converts synthesis output back to 8 kHz. It accepts only the selected media profile, drops duplicate or delayed sequence numbers, bounds its buffering and uses engine cancellation, checkpoints and provider-style clear events. Simulated calls use diagnostic audio and fixed mock STT, with exact text available through scripted dialogue. WebSocket closure releases the Redis media lease and finalizes the job where possible. Persisted deadlines reclaim unresolved sessions.

Call History shows masked numbers, session summaries, lifecycle events, usage, evidence citations, staff requests and paginated search. Transcript storage requires a separate setting. Raw audio stays in bounded memory.

The Plivo adapter implements the prospective HTTP request format, hangup, XML media response, and request authentication independently of the dispatch service. The deployed worker uses the mock adapter and the live webhook route rejects every request in this release. Inbound, transfer and hold are simulated states. The deployment contains no carrier traffic path.
