# PageWise — Synthetic Retrieval Evaluation

Fixture: 6 synthetic contract pages, 12 questions (10 answerable). One chunk per page.
Embedding provider: Local FastEmbed 0.10.0 (BAAI/bge-small-en-v1.5).
Environment: Python 3.12.16, Linux x86_64, NumPy 2.5.5, rank-bm25 0.2.2.
Retrieval candidates: 20; rerank top-k: 5; RRF k: 60.

## Measured retrieval results

| Configuration | Hit@1 | Hit@5 | All gold pages @5 | Mean Recall@5 | MRR@5 | Retrieval p95 (ms) |
|---|---:|---:|---:|---:|---:|---:|
| BM25 | 9/10 (90.0%) | 10/10 (100.0%) | 10/10 (100.0%) | 100.0% | 0.9333 | 6.443 |
| Dense cosine | 10/10 (100.0%) | 10/10 (100.0%) | 10/10 (100.0%) | 100.0% | 1.0000 | 7.006 |
| Hybrid BM25 + dense (RRF) | 10/10 (100.0%) | 10/10 (100.0%) | 10/10 (100.0%) | 100.0% | 1.0000 | 8.567 |
| Hybrid + reranker | 10/10 (100.0%) | 10/10 (100.0%) | 10/10 (100.0%) | 100.0% | 1.0000 | 6.868 |

Hit@k means at least one gold page; All gold pages @5 and mean recall also expose multi-page misses.
Unanswerable queries are excluded from ranking accuracy, but included in retrieval timing.
Timing measures one retrieval call (plus reranking where indicated), with embeddings and index precomputed. It excludes document ingestion, API/network calls, answer generation, and cache. Small-fixture timing is not production latency.

## Per-question ranked pages

| Question | Gold | BM25 | Dense cosine | Hybrid BM25 + dense (RRF) | Hybrid + reranker |
|---|---|---|---|---|---|
| q01 | [2] | [2, 4, 6, 1, 3] | [2, 1, 4, 3, 6] | [2, 4, 1, 6, 3] | [2, 4, 6, 1, 3] |
| q02 | [3] | [3, 4, 1, 5, 6] | [3, 1, 5, 2, 4] | [3, 1, 4, 5, 2] | [3, 4, 1, 5, 2] |
| q03 | [4] | [4, 6, 1, 2, 3] | [4, 2, 5, 6, 3] | [4, 2, 6, 5, 1] | [4, 2, 6, 5, 3] |
| q04 | [5] | [5, 2, 6, 1, 4] | [5, 4, 3, 2, 1] | [5, 2, 4, 3, 6] | [5, 2, 4, 3, 1] |
| q05 | [6] | [6, 5, 4, 3, 1] | [6, 2, 4, 3, 5] | [6, 4, 5, 2, 3] | [6, 5, 4, 2, 3] |
| q06 | [3, 4] | [6, 1, 4, 2, 3] | [3, 2, 5, 4, 1] | [3, 2, 6, 1, 4] | [3, 2, 4, 5, 1] |
| q07 | [2, 5] | [2, 5, 4, 6, 1] | [2, 5, 6, 1, 4] | [2, 5, 6, 4, 1] | [2, 5, 6, 1, 4] |
| q08 | [] | [1, 6, 3, 4, 2] | [4, 1, 3, 2, 5] | [1, 4, 3, 6, 2] | [1, 4, 3, 2, 6] |
| q09 | [] | [4, 1, 6, 3, 2] | [1, 5, 2, 3, 4] | [1, 4, 5, 2, 3] | [1, 5, 4, 2, 3] |
| q10 | [1] | [1, 4, 3, 6, 2] | [1, 3, 2, 6, 4] | [1, 3, 4, 2, 6] | [1, 3, 4, 2, 6] |
| q11 | [4] | [4, 1, 3, 6, 2] | [4, 5, 2, 3, 1] | [4, 1, 3, 5, 2] | [4, 5, 2, 3, 1] |
| q12 | [6] | [6, 4, 2, 1, 3] | [6, 2, 1, 5, 4] | [6, 2, 4, 1, 5] | [6, 4, 2, 1, 3] |

## Answer abstention

Not measured. Run with --embeddings gemini --answers to measure actual emitted refusal responses.

## Limits

This small synthetic smoke benchmark does not establish real-document or production performance. Hit@5 is especially permissive with only six pages. No claim is made for PDF parsing, parent-child chunking, multi-turn rewriting, answer verification, cache hit latency, end-to-end latency, or dollar cost. Unmeasured metrics are intentionally omitted.

Reproduce from the repository root: `python backend/eval/run_eval.py` for BM25; `python backend/eval/run_eval.py --embeddings gemini` for the configured semantic embeddings; or install fastembed and use `--embeddings local --output backend/docs/local-results.md` for a separate local model comparison.
