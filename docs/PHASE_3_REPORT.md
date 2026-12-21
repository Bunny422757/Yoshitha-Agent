# Yoshitha Agent Phase 3 implementation report

## Scope and implementation

Phase 3 extends the existing modular FastAPI, React and PostgreSQL application with approved knowledge retrieval. The [architecture diagram](RAG_ARCHITECTURE.md) shows how crawlers and uploaded documents become reviewed evidence and how the WebSocket voice session receives deterministic answers. PostgreSQL uses forced tenant RLS, organization-qualified references, explicit runtime permissions and Alembic revision `0002_knowledge`.

The Knowledge Base supports source activation, bounded website scans, PDF/DOCX/TXT/CSV/XLSX upload, safe extraction, duplicate detection, versioning, document review, project aliases, separately approved facts, re-indexing, deletion tombstones and freshness information. The Retrieval Playground shows evidence, citations, ranking scores, project matches and latency. The voice engine carries a project across follow-up questions and uses the existing microphone, speech playback and cancellation path. The session retains bounded dialogue history and budget/location signals. It can offer sales assistance without recording a callback or appointment.

The response path is extractive and local. Commercial facts must come from approved evidence, carry an active validity window and agree with any other current approved record. RAG and the voice response path do not assert legal title, guarantees or investment returns. Sources without approved evidence cause the system to ask for clarification or abstain. The mock audio path continues to use diagnostic tones.

## Official-source verification

The Windows API checked robots.txt and one sitemap, attempted 23 sources and extracted 19 usable pages. All 19 were imported as drafts into an isolated local review workspace. They produced 134 indexed chunks with 134 local vectors and zero approved documents. The official source list and 12 project-directory candidates are in the [Knowledge Base guide](KNOWLEDGE_BASE.md#official-source-inventory). They have not been authenticated as active inventory.

The Linux container initially rejected the official server certificate chain because its trust store lacked the issuer available on Windows. With an optional approved CA mount, a full container dry run used verified HTTPS, processed 19 documents and stored none. The canonical hostname, public DNS pinning and certificate checks remain active.

## Model and quality

The selected quantized multilingual E5-small model improved held-out Recall@1 from 56.82% with lexical retrieval to 82.58% with offline hybrid ranking. Offline Recall@5 was 98.48% for both methods. The PostgreSQL application benchmark recorded 98.48% Recall@5, 100% project identification, 98.48% grounded-answer correctness, and 100% unsupported-question abstention on the held-out set. Median and P95 retrieval were 37 ms and 49 ms in the final run. There were zero accepted unsupported answers. The corpus is synthetic and small. Mixed and Romanized Recall@5 was 94.12%. See [retrieval evaluation](RETRIEVAL_EVALUATION.md) for methodology, baseline, model comparison, CPU and latency profiles, and the intent-routing failure analysis.

## Verified conversations from the synthetic test workspace

| Customer turn | Verified application behavior |
| --- | --- |
| “What amenities are there at the synthetic project?” | Cites the approved QA document and quotes its shaded walking loop and butterfly garden. |
| “कहाँ है?” after a Telugu question naming Demo Meadows | Resolves the project from the preceding turn and uses the approved location section. |
| “What is the price?” after discussing Demo Meadows | Reuses the session project. With a single approved current fact, it cites the fixture price. Conflicting approved facts or absent current evidence produce an abstention. |
| “Can you confirm a Saturday appointment at Cedar Loom?” | Abstains when no verified slots exist and offers sales-team assistance. |

The quoted sample properties and prices are QA fixtures. The official website import provided no customer-facing approved facts.

## Verification and files

- **Backend** — 85 Pytest cases with PostgreSQL and Redis, including Phase 1/2 regression, Alembic upgrade and downgrade, absence of schema drift, tenant isolation, archive and expiry enforcement, mock voice retrieval and parser safety.
- **Frontend** — production TypeScript/Vite build, three Vitest checks and four Chromium Playwright tests, including Knowledge Base approval, retrieval, mobile layout, 20-turn voice and barge-in.
- **Runtime** — local PostgreSQL, Redis, FastAPI and Vite healthy on Docker. The public website was independently crawled from Windows. Docker certificate trust was verified separately.
- **Backend code** — `backend/app/knowledge/`, `backend/alembic/versions/0002_knowledge_knowledge_retrieval.py`, model/provisioning/readiness changes, and voice session integration.
- **Frontend code** — `frontend/src/knowledge/`, workspace routing, voice citations, and `frontend/e2e/knowledge.spec.ts`.
- **Evaluation and operations** — `backend/evaluation/`, backend tests, model installer, environment template, Compose mount, README and Phase 3 documentation.

## Launch and Phase 4

The verified local UI is [127.0.0.1:5173](http://127.0.0.1:5173/) and the readiness endpoint is [127.0.0.1:8000/health/ready](http://127.0.0.1:8000/health/ready). See [native Windows and Docker commands](../README.md). Screenshots are in the ignored local `knowledge-evidence/` directory and use synthetic data.

Coforge, live speech and outbound telephony remained disabled. OCR remains a manual review step for image-heavy PDFs. Staff approval is required before publishing an official source. An evidence excerpt stays in its approved language when corresponding Telugu or Hindi text is unavailable. Phase 4 needs a reviewed company corpus with native multilingual judgments, commercial fact owners and renewal rules, recorded consent and handoff workflows, representative load tests, and privacy review of any future telephony integration.
