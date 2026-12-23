"""Reproducible retrieval evaluation on a small synthetic contract.

Default is offline BM25; Gemini and local embedding comparisons
are opt-in. No generated latency, cost or accuracy placeholders.
"""
import argparse
import asyncio
import json
import platform
from importlib.metadata import version
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import numpy as np

BASE_DIR = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(BASE_DIR))

from backend.app.core.config import settings
from backend.app.ingestion.chunker import DocumentChunk
from backend.app.retrieval.hybrid_search import HybridSearcher
from backend.app.retrieval.reranker import Reranker


def load_dataset(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def create_synthetic_corpus() -> List[DocumentChunk]:
    """Generates a structured multi-page document corpus matching dataset.jsonl for deterministic testing."""
    pages_text = [
        (1, "Executive Summary", "This Agreement is made on January 1, 2025. The initial term of the contract is 24 months from the effective date, renewing automatically unless terminated."),
        (2, "Term & Termination", "Either party may terminate the agreement by providing 30 days written notice to the other party. Customer retains ownership of pre-existing data."),
        (3, "Fees & Payment Terms", "The annual contract value is $120,000 billed quarterly in advance. Invoices unpaid after 30 days accrue 1.5% monthly interest."),
        (4, "Confidentiality & Remedies", "Remedies available for breach of confidentiality include injunctive relief and liquidated damages up to the contract value. After 45 days the provider may suspend access upon 5 days notice. Cyber liability insurance of $5,000,000 is required."),
        (5, "Service Level Agreement", "If monthly availability falls below 99.9%, a 10% credit applies; below 99.0%, a 25% credit applies. Vendor retains core platform IP and grants customer an irrevocable license."),
        (6, "Governing Law & Assignment", "The laws of the State of Delaware govern this Agreement, with jurisdiction in New Castle County. Assignment is permitted to an affiliate or in connection with a merger upon notice."),
    ]
    chunks = []
    for page, section, text in pages_text:
        chunks.append(DocumentChunk(
            chunk_id=f"doc1_p{page}",
            doc_id="sample_contract.pdf",
            page=page,
            section=section,
            text=text,
            parent_text=text,
        ))
    return chunks




def validate_dataset(items, corpus):
    known_pages = {chunk.page for chunk in corpus}
    if not items or len({item["id"] for item in items}) != len(items):
        raise ValueError("Dataset must contain unique question IDs.")
    for item in items:
        gold = set(item["gold_pages"])
        if bool(gold) == (item["type"] == "unanswerable") or not gold <= known_pages:
            raise ValueError(f"Invalid gold pages: {item['id']}")


def compute_metrics(items, retrieved_page_lists, latencies):
    if len(items) != len(retrieved_page_lists) or len(items) != len(latencies):
        raise ValueError("Each query needs a ranking and measured latency.")
    hit1 = hit5 = all5 = 0
    rr, recall = [], []
    for item, pages in zip(items, retrieved_page_lists):
        gold = set(item["gold_pages"])
        if not gold:
            continue
        pages = list(dict.fromkeys(pages))[:5]
        top5 = set(pages[:5])
        hit1 += bool(gold.intersection(pages[:1]))
        hit5 += bool(gold.intersection(top5))
        all5 += gold <= top5
        recall.append(len(gold & top5) / len(gold))
        rr.append(next((1 / rank for rank, page in enumerate(pages, 1)
                        if page in gold), 0.0))
    n = len(rr)
    return {
        "n": n, "hit1": hit1, "hit5": hit5, "all5": all5,
        "recall5": float(np.mean(recall)) if n else None,
        "mrr": float(np.mean(rr)) if n else None,
        "p95_ms": float(np.percentile(latencies, 95)) if latencies else None,
    }


def checked_embeddings(vectors, expected):
    matrix = np.asarray(vectors, dtype=np.float32)
    if (matrix.ndim != 2 or matrix.shape[0] != expected
            or matrix.shape[1] == 0 or not np.isfinite(matrix).all()
            or np.any(np.linalg.norm(matrix, axis=1) == 0)):
        raise ValueError("Embedding provider returned invalid or missing vectors; no benchmark written.")
    return matrix.tolist()


async def embed_all(provider, texts, model_name):
    if provider == "gemini":
        from backend.app.llm.gemini_client import gemini_client
        if not gemini_client.api_key:
            raise ValueError("Set GEMINI_API_KEY to run the Gemini evaluation.")
        vectors = await gemini_client.embed_texts(texts, max_quota_chunks=len(texts))
        label = f"Gemini ({gemini_client.embedding_model})"
    else:
        from fastembed import TextEmbedding
        model = TextEmbedding(model_name=model_name)
        vectors = [v.tolist() for v in model.embed(texts)]
        label = f"Local FastEmbed {version('fastembed')} ({model_name})"
    return checked_embeddings(vectors, len(texts)), label


def fmt_count(count, n):
    return f"{count}/{n} ({count / n:.1%})" if n else "N/A"


async def run_evaluation(provider="none", model_name="BAAI/bge-small-en-v1.5",
                         output=None, answers=False):
    items = load_dataset(Path(__file__).with_name("dataset.jsonl"))
    corpus = create_synthetic_corpus()
    validate_dataset(items, corpus)
    texts = [c.text for c in corpus]
    queries = [item["question"] for item in items]
    if answers and provider != "gemini":
        raise ValueError("--answers requires --embeddings gemini.")
    if provider == "none":
        doc_vectors, query_vectors = [], [[] for _ in items]
        embedding_label = "None (offline sparse retrieval only)"
    else:
        all_vectors, embedding_label = await embed_all(provider, texts + queries, model_name)
        doc_vectors, query_vectors = all_vectors[:len(texts)], all_vectors[len(texts):]

    searcher = HybridSearcher(texts, doc_vectors, rrf_k=settings.RRF_K)
    reranker = Reranker(top_k=settings.TOP_K_RERANK)
    modes = [("BM25", "bm25", False)]
    if provider != "none":
        modes += [("Dense cosine", "vector", False),
                  ("Hybrid BM25 + dense (RRF)", "hybrid", False),
                  ("Hybrid + reranker", "hybrid", True)]
    results = []
    detail = {}
    output_answers = []
    for label, mode, rerank in modes:
        rankings, latencies = [], []
        for item, vector in zip(items, query_vectors):
            query = item["question"]
            start = time.perf_counter()
            candidates = searcher.search(query, vector if mode != "bm25" else [],
                                         mode=mode, top_k=settings.TOP_K_RETRIEVAL)
            if rerank:
                ranked = reranker.rerank(query, candidates, corpus, mode=mode)
                pages = [entry["page"] for entry in ranked["top_chunks"]]
            else:
                pages = [corpus[entry["index"]].page for entry in candidates]
            latencies.append((time.perf_counter() - start) * 1000)
            rankings.append(list(dict.fromkeys(pages))[:5])
            if answers and rerank:
                from backend.app.pipeline.answer import generate_grounded_answer
                response = await generate_grounded_answer(
                    query, ranked["top_chunks"], ranked["is_confident"])
                # Use actual emitted answer, not gold labels or confidence alone.
                actual = response["answer"].strip()
                refused = actual.casefold().rstrip(".") == "i couldn't find this information in the document"
                output_answers.append({
                    "id": item["id"], "expected_refusal": item["type"] == "unanswerable",
                    "actual_refusal": refused, "answer": actual,
                })
        results.append((label, compute_metrics(items, rankings, latencies)))
        detail[label] = rankings
    lines = [
        "# PageWise — Synthetic Retrieval Evaluation",
        "",
        f"Fixture: {len(corpus)} synthetic contract pages, {len(items)} questions "
        f"({sum(bool(i['gold_pages']) for i in items)} answerable). One chunk per page.",
        f"Embedding provider: {embedding_label}.",
        f"Environment: Python {platform.python_version()}, {platform.system()} {platform.machine()}, NumPy {np.__version__}, rank-bm25 {version('rank-bm25')}.",
        f"Retrieval candidates: {settings.TOP_K_RETRIEVAL}; rerank top-k: {settings.TOP_K_RERANK}; RRF k: {settings.RRF_K}.",
        "",
        "## Measured retrieval results",
        "",
        "| Configuration | Hit@1 | Hit@5 | All gold pages @5 | Mean Recall@5 | MRR@5 | Retrieval p95 (ms) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for label, m in results:
        lines.append(f"| {label} | {fmt_count(m['hit1'], m['n'])} | {fmt_count(m['hit5'], m['n'])} "
                     f"| {fmt_count(m['all5'], m['n'])} | {m['recall5']:.1%} | {m['mrr']:.4f} | {m['p95_ms']:.3f} |")
    lines += ["", "Hit@k means at least one gold page; All gold pages @5 and mean recall also expose multi-page misses.",
              "Unanswerable queries are excluded from ranking accuracy, but included in retrieval timing.",
              "Timing measures one retrieval call (plus reranking where indicated), with embeddings and index precomputed. "
              "It excludes document ingestion, API/network calls, answer generation, and cache. Small-fixture timing is not production latency.",
              "", "## Per-question ranked pages", "",
              "| Question | Gold | " + " | ".join(detail) + " |",
              "|---|---|" + "---|" * len(detail)]
    for idx, item in enumerate(items):
        lines.append(f"| {item['id']} | {item['gold_pages']} | " +
                     " | ".join(str(rankings[idx]) for rankings in detail.values()) + " |")
    lines += ["", "## Answer abstention", ""]
    if output_answers:
        negatives = [row for row in output_answers if row["expected_refusal"]]
        positives = [row for row in output_answers if not row["expected_refusal"]]
        lines += [
            f"Exact refusal phrase on unanswerable queries: {fmt_count(sum(r['actual_refusal'] for r in negatives), len(negatives))}.",
            f"Exact refusal phrase on answerable queries (false refusal): {fmt_count(sum(r['actual_refusal'] for r in positives), len(positives))}.",
            "Uses the actual grounded-answer function with hybrid reranking; exact phrase matching is conservative and does not grade paraphrased refusals or factual correctness.",
            "", "| Question | Expected refusal | Actual refusal |", "|---|---|---|",
        ]
        lines += [f"| {r['id']} | {r['expected_refusal']} | {r['actual_refusal']} |" for r in output_answers]
    else:
        lines.append("Not measured. Run with --embeddings gemini --answers to measure actual emitted refusal responses.")
    lines += ["", "## Limits", "",
              "This small synthetic smoke benchmark does not establish real-document or production performance. Hit@5 is especially permissive with only six pages. "
              "No claim is made for PDF parsing, parent-child chunking, multi-turn rewriting, answer verification, "
              "cache hit latency, end-to-end latency, or dollar cost. Unmeasured metrics are intentionally omitted.",
              "", "Reproduce from the repository root: `python backend/eval/run_eval.py` for BM25; "
              "`python backend/eval/run_eval.py --embeddings gemini` for the configured semantic embeddings; "
              "or install fastembed and use `--embeddings local --output backend/docs/local-results.md` for a separate local model comparison.", ""]
    report = "\n".join(lines)
    report_path = Path(output) if output else BASE_DIR / "backend/docs/results.md"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report, encoding="utf-8")
    if output_answers:
        report_path.with_suffix(".answers.json").write_text(json.dumps(output_answers, indent=2), encoding="utf-8")
    print(report)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--embeddings", choices=["none", "gemini", "local"], default="none")
    parser.add_argument("--local-model", default="BAAI/bge-small-en-v1.5")
    parser.add_argument("--answers", action="store_true", help="Opt in to Gemini answer generation (may use paid quota).")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    asyncio.run(run_evaluation(args.embeddings, args.local_model, args.output, args.answers))
