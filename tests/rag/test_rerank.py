"""Unit tests for RAG reranker and offline lexical fallback."""

from __future__ import annotations

from techradar.rag.rerank import LexicalFallbackReranker, Reranker, sigmoid


def test_lexical_fallback_reranker_scores_and_orders_relevant_passages() -> None:
    reranker = LexicalFallbackReranker()
    assert isinstance(reranker, Reranker)
    assert reranker.score("test", []) == []

    scores = reranker.score(
        "What is B+ tree indexing in databases?",
        [
            "Unrelated gardening notes about tomatoes.",
            "B+ tree indexing organizes database records in balanced leaf nodes.",
        ],
    )
    assert len(scores) == 2
    assert all(0.0 <= s <= 1.0 for s in scores)
    assert scores[1] > scores[0]
    assert 0.0 < sigmoid(0.0) < 1.0
