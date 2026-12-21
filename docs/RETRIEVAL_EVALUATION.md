# Retrieval evaluation

## Corpus and protocol

The repository includes 200 individually written questions in `backend/evaluation/development.tsv` and `backend/evaluation/held-out.tsv`. Each split has 25 English, 25 Telugu, 25 Hindi and 25 mixed-language or Romanized questions. The fictional corpus includes 16 approved chunks across two synthetic projects, general documents and distractors. Ground truth defines expected evidence, abstention or clarification. Cases cover aliases, misspellings, project and location searches, amenities, follow-ups, comparisons and unsupported current commercial claims. Separate PostgreSQL integration tests cover stale and conflicting structured facts. Native speakers and Yoshitha reviewers have yet to annotate an independent company corpus.

Use the development split for implementation decisions and the held-out split for measurement. A comparison has two expected evidence IDs. Recall@k is the fraction of expected evidence in the top *k*. MRR uses the first relevant rank and nDCG rewards both relevance and rank position. Grounded-answer correctness requires the expected citation set and a grounded outcome. Abstention requires no accepted evidence citation on unsupported cases. Project accuracy is measured on supported questions linked to a known project.

The offline comparator ranks the same 16 chunks without application namespace, project or intent filters. The application benchmark uses the actual PostgreSQL runtime role, seed evidence, local ONNX model, pgvector, RRF, deterministic answers and production filters. Timings exclude browser audio, app login and speech rendering. CPU time and peak resident memory are process measurements on the Windows development host.

## Ranking and model selection

| Held-out offline method | Recall@1 | Recall@3 | Recall@5 | MRR@5 | nDCG@5 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Lexical BM25 | 56.82% | 90.91% | 98.48% | 0.7480 | 0.8078 |
| E5-small semantic | 59.85% | 81.82% | 90.15% | 0.7278 | 0.7679 |
| MiniLM semantic | 53.79% | 75.00% | 80.30% | 0.6576 | 0.6914 |
| MiniLM hybrid | 70.45% | 96.97% | 96.97% | 0.8434 | 0.8763 |
| E5-small hybrid | 82.58% | 96.97% | 98.48% | 0.9104 | 0.9283 |

On development questions, E5-small hybrid Recall@1 was 79.11% and nDCG@5 was 0.9205. MiniLM hybrid reached 75.95% and 0.9047. Both reached 100% Recall@5 on development. E5-small preserved the lexical held-out Recall@5 and put evidence higher in the ranking. It was selected for that gain.

| Held-out CPU profile | Median embedding | P95 embedding | Median ranking total | Corpus embedding time | Process CPU | Peak RSS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Quantized E5-small | 9.02 ms | 12.43 ms | 9.92 ms | 126.88 ms | 2.19 s | 551.8 MiB |
| Quantized MiniLM | 5.84 ms | 7.48 ms | 6.43 ms | 88.44 ms | 1.48 s | 551.6 MiB |

Quantized ONNX artifacts were measured directly. The full-precision versions, larger base models, cross-encoder reranking and HNSW were outside this measurement.

## PostgreSQL application results

| Measure | Development baseline | Development final | Held-out baseline | Held-out final |
| --- | ---: | ---: | ---: | ---: |
| Grounded-answer correctness | 93.67% | 100% | 95.45% | 98.48% |
| Unsupported-question abstention | 94.12% | 100% | 96.67% | 100% |
| Project identification | 100% | 100% | 100% | 100% |
| Median retrieval | 30 ms | 38 ms | 32.5 ms | 37 ms |
| P95 retrieval | 37 ms | 48 ms | 44 ms | 49 ms |

Baseline used the initial safe evidence and intent rules. Development errors motivated more general handling of NRI service questions, amenities synonyms, and project-only fallback. The final held-out run recorded zero accepted answers on unsupported cases. No benchmark result establishes production accuracy.

| Held-out application query language | Recall@1 | Recall@3 | Recall@5 | MRR@5 | nDCG@5 |
| --- | ---: | ---: | ---: | ---: | ---: |
| All | 95.45% | 98.48% | 98.48% | 0.9848 | 0.9848 |
| English | 96.67% | 100% | 100% | 1.0000 | 1.0000 |
| Telugu | 97.06% | 100% | 100% | 1.0000 | 1.0000 |
| Hindi | 97.06% | 100% | 100% | 1.0000 | 1.0000 |
| Mixed and Romanized | 91.18% | 94.12% | 94.12% | 0.9412 | 0.9412 |

The remaining held-out miss used a Romanized Hindi contact question that the intent rules classified as location. The approved contact chunk was filtered out before lexical and semantic ranking. This result is attributable to intent routing. Mixed-language Recall@5 remains below 95% on this split. The fixtures predominantly contain English evidence. Grounded citations and localized templates were verified, while quote translation and native-speaker voice quality were outside this benchmark.

## Reproduce on Windows

Run from the repository root using the local PostgreSQL and Redis services and the approved PowerShell environment loader.

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force
. .\scripts\use-local-services.ps1
Set-Location backend
uv sync --locked --python 3.12
uv run --no-sync python -m app.knowledge.install_model e5-small
uv run --no-sync python -m app.knowledge.install_model minilm
uv run --no-sync python -m evaluation.retrieval ../.local/embeddings/e5-small --split development
uv run --no-sync python -m evaluation.retrieval ../.local/embeddings/e5-small --split held-out
uv run --no-sync python -m evaluation.retrieval ../.local/embeddings/minilm --family minilm --split held-out
uv run --no-sync python -m evaluation.application
```

The application benchmark creates a synthetic scratch database and role on loopback and removes both when the run ends. No provider credentials are required.
