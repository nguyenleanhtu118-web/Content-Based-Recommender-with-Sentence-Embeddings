"""Unit tests for ranking utilities, metrics, Cold-Start, and dataset splitting."""

import numpy as np

from src.data.live_search import build_web_search_url
from src.data.sample_data import load_sample_catalog_and_embeddings
from src.data.vietnamese_dataset import build_eval_splits_from_catalog
from src.evaluation.metrics import (
    catalog_coverage,
    evaluate_recommendations,
    intra_list_diversity,
    ndcg_at_k,
    precision_at_k,
)
from src.models.base import compute_recency_weights, mmr_rerank
from src.models.cold_start import ColdStartHandler
from src.models.neural_recommender import NeuralContentRecommender
from src.models.tfidf_baseline import TfidfRecommender


def test_recency_weights_sum_to_one_and_prioritize_latest() -> None:
    weights = compute_recency_weights(5, decay=0.85)
    assert len(weights) == 5
    assert np.isclose(weights.sum(), 1.0)
    assert np.all(np.diff(weights) > 0)


def test_mmr_rerank_respects_diversity() -> None:
    # Two near-identical items (0, 1) and one distinct item (2)
    emb = np.array(
        [
            [1.0, 0.0],
            [0.999, 0.044],
            [0.0, 1.0],
        ],
        dtype=np.float32,
    )
    emb /= np.linalg.norm(emb, axis=1, keepdims=True)
    cand = np.array([0, 1, 2])
    rel = np.array([0.95, 0.94, 0.70], dtype=np.float32)

    pure_rel = mmr_rerank(cand, rel, emb, top_k=2, mmr_lambda=1.0)
    diverse = mmr_rerank(cand, rel, emb, top_k=2, mmr_lambda=0.4)
    assert pure_rel == [0, 1]
    assert diverse == [0, 2]


def test_metrics_computation() -> None:
    gt = {"A", "C"}
    recs = ["A", "B", "C", "D"]
    assert precision_at_k(recs, gt, 2) == 0.5
    assert 0.0 < ndcg_at_k(recs, gt, 4) <= 1.0
    assert catalog_coverage([recs], total_catalog_items=8, k=4) == 0.5

    emb = np.eye(4, dtype=np.float32)
    id_to_idx = {"A": 0, "B": 1, "C": 2, "D": 3}
    assert np.isclose(intra_list_diversity(recs, id_to_idx, emb, 4), 1.0)

    summary = evaluate_recommendations([recs], [gt], id_to_idx, emb, 8, k_values=(2, 4))
    assert "Precision@2" in summary and "Diversity@4" in summary


def test_models_and_splits_end_to_end() -> None:
    df, emb, users = load_sample_catalog_and_embeddings()
    baseline = TfidfRecommender(df)
    neural = NeuralContentRecommender(df, emb)
    cold = ColdStartHandler(neural)

    hist = users[0]["history"]
    b_recs = baseline.recommend_for_user(hist, top_k=5)
    n_recs = neural.recommend_for_user(hist, top_k=5, mmr_lambda=0.7)
    c_recs = cold.recommend(preferred_categories=["công nghệ"], top_k=5)

    assert len(b_recs) == 5
    assert len(n_recs) == 5
    assert len(c_recs) == 5
    assert all(r.news_id not in hist for r in n_recs)

    _, splits = build_eval_splits_from_catalog(df, min_user_history=3, max_eval_users=16, cold_start_eval_users=8)
    assert len(splits["val_warm"]) > 0
    assert len(splits["test_warm"]) > 0
    assert len(splits["test_cold"]) > 0


def test_build_web_search_url() -> None:
    url = build_web_search_url("trí tuệ nhân tạo")
    assert url.startswith("https://news.google.com/search?q=")
