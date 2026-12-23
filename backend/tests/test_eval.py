import pytest

from backend.eval.run_eval import (
    checked_embeddings, compute_metrics, create_synthetic_corpus,
    load_dataset, validate_dataset,
)
from pathlib import Path


def test_metrics_distinguish_hit_and_multi_page_coverage():
    items = [
        {"gold_pages": [1, 2], "type": "multi-hop"},
        {"gold_pages": [3], "type": "lookup"},
        {"gold_pages": [], "type": "unanswerable"},
    ]
    result = compute_metrics(items, [[1, 1, 4], [4, 3], [5]], [2, 3, 4])
    assert result["n"] == 2
    assert result["hit1"] == 1
    assert result["hit5"] == 2
    assert result["all5"] == 1
    assert result["recall5"] == pytest.approx(0.75)
    assert result["mrr"] == pytest.approx(0.75)
    assert "refusal_accuracy" not in result


def test_mrr_is_truncated_at_five_and_misses_count():
    items = [{"gold_pages": [6], "type": "lookup"}]
    assert compute_metrics(items, [[1, 2, 3, 4, 5, 6]], [1])["mrr"] == 0


def test_mismatched_results_rejected():
    with pytest.raises(ValueError):
        compute_metrics([{"gold_pages": [1]}], [], [])


@pytest.mark.parametrize("vectors", [[[0, 0]], [[float("nan"), 1]], [[1, 1], [1, 1]]])
def test_invalid_embeddings_rejected(vectors):
    with pytest.raises(ValueError):
        checked_embeddings(vectors, 1)


def test_valid_embeddings():
    assert checked_embeddings([[1, 2]], 1) == [[1.0, 2.0]]


def test_fixture_gold_labels_valid():
    path = Path(__file__).resolve().parents[1] / "eval/dataset.jsonl"
    validate_dataset(load_dataset(path), create_synthetic_corpus())
