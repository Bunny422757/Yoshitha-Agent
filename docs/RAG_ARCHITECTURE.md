# Phase 3 retrieval architecture

```mermaid
flowchart LR
    Web[Official public site] --> Ingest[Bounded crawler and text extraction]
    Upload[Administrator upload] --> Ingest
    Ingest --> Draft[Versioned draft documents]
    Draft --> Review[Administrator review]
    Review --> Evidence[Approved chunks and verified facts]
    Draft --> Preview[Administrator preview]
    Voice[Authenticated voice session] --> Query[Language, intent and project context]
    Playground[Retrieval Playground] --> Query
    Query --> Scope[Tenant and applicability filters]
    Scope --> Lex[Unicode token matching and BM25]
    Scope --> Dense[Local ONNX embeddings and pgvector cosine]
    Scope --> Facts[Current structured facts]
    Lex --> Fusion[Reciprocal Rank Fusion]
    Dense --> Fusion
    Evidence --> Scope
    Fusion --> Answer[Extract, clarify or abstain]
    Facts --> Answer
    Answer --> Voice
    Answer --> Playground
```

FastAPI uses the existing async SQLAlchemy session factory. Migration `0002_knowledge` extends `knowledge_documents` and adds `knowledge_sources`, `knowledge_chunks`, `project_knowledge`, `property_facts`, `knowledge_reviews` and `retrieval_audits`. The migration keeps version and content hashes unique per source. Project and source relationships use organization-qualified foreign keys. Each new table has forced PostgreSQL row-level security. The runtime role is provisioned after each migration.

Text extraction preserves headings and sections. Indexing converts sections into chunks of at most 480 characters and hashes their headings and text. Identical chunks reuse their existing vector within a tenant and model fingerprint. Unicode NFKC, decimal normalization and Unicode letter and mark tokens cover Telugu and Devanagari without stripping combining marks. Topic synonyms bridge multilingual and Romanized phrases. Project resolution uses exact names and approved aliases first, then a conservative fuzzy threshold for multiword names.

Queries apply tenant, source, document state, verification time, project context and topic filters before lexical and dense candidate retrieval. PostgreSQL's token overlap narrows lexical candidates. Application BM25 scores a bounded candidate pool. pgvector performs exact cosine ordering on compatible stored vectors. Reciprocal Rank Fusion merges the two lists. No HNSW or reranker is provisioned at the current corpus size. Benchmark them on a representative corpus before accepting a recall or resource trade-off. [pgvector documentation](https://github.com/pgvector/pgvector#querying)

Customer responses use a verified fact or quote approved descriptive evidence with citations. Language-specific deterministic templates handle abstention, clarification and citation phrasing. Source text remains in its approved language, so a Telugu or Hindi wrapper may quote English when only English evidence is available. Comparing two projects requires evidence for both. High-risk commercial topics are handled by the structured fact path. Legal title and investment return claims are outside that path. A callback or appointment is only suggested or referred to a human workflow.

Voice uses its existing session, cancellation, playback and barge-in handling. Project context stays in the authenticated session. It uses a separate tenant-scoped database transaction for each lookup. Knowledge returns evidence or a deterministic action through the existing voice response pipeline. Local model inference opens no provider connection. Coforge remains disabled and the Phase 2 speech and planning providers remain in mock mode.

## Embedding model

The default model is **multilingual-e5-small**, with a revision-pinned, quantized CPU ONNX artifact and SHA-256 verification. Its development hybrid Recall@1 and nDCG@5 exceeded MiniLM on the same synthetic questions. MiniLM was faster. E5 uses 384-dimensional vectors, short local tokenization, masked mean pooling and cosine normalization. The model requires matching query and passage prefixes. The application falls back to Unicode lexical retrieval when no model is installed. [E5 model card](https://huggingface.co/intfloat/multilingual-e5-small), [Pinned ONNX artifacts](https://huggingface.co/Xenova/multilingual-e5-small/tree/761b726dd34fb83930e26aab4e9ac3899aa1fa78)

E5-small and E5-base use MIT, BGE-M3 uses MIT, and multilingual MiniLM uses Apache 2.0 according to their published model cards. Preserve applicable notices when redistributing artifacts. E5-base and BGE-M3 were screened as larger candidates. The runtime comparison used the two compatible 384-dimensional builds. [E5-base](https://huggingface.co/intfloat/multilingual-e5-base), [BGE-M3](https://huggingface.co/BAAI/bge-m3), [MiniLM](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2)
