"""FastAPI application serving Search, Personalized Recommendations, Cold Start, and Web UI."""

import json
from pathlib import Path
import re
import time
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
import requests
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from src.config import PROJECT_ROOT, load_config
from src.data.live_search import (
    build_web_search_url,
    fetch_live_news,
    find_matching_web_articles,
)
from src.data.sample_data import load_sample_catalog_and_embeddings
from src.data.vietnamese_dataset import build_eval_splits_from_catalog
from src.evaluation.evaluator import run_benchmark
from src.evaluation.metrics import intra_list_diversity
from src.models.base import Recommendation
from src.models.cold_start import ColdStartHandler
from src.models.embedding_encoder import SentenceEmbeddingEncoder
from src.models.neural_recommender import NeuralContentRecommender
from src.models.tfidf_baseline import TfidfRecommender
from src.api.schemas import (
    AddArticleRequest,
    AddHistoryRequest,
    ArticleCard,
    ArticleDetailResponse,
    ColdStartRequest,
    FeedResponse,
    RecommendUserRequest,
    SearchRequest,
    SystemStatusResponse,
    UserOption,
)


class RecommenderState:
    """Holds loaded catalog, models, demo users, and evaluation metrics in memory."""

    def __init__(self) -> None:
        self.cfg = load_config()
        self.dataset_mode = self.cfg["data"].get("dataset", "vietnamese-news")
        self.encoder_name = self.cfg["model"]["hf_model_name"]
        self.live_query_encoder = False
        self.is_preview_mode = False
        self.splits: Optional[Dict[str, Any]] = None

        processed_dir = Path(self.cfg["data"]["processed_dir"])
        catalog_path = processed_dir / "catalog.csv"
        emb_path = processed_dir / "item_embeddings.npy"

        if catalog_path.exists() and emb_path.exists():
            self.catalog_df = pd.read_csv(catalog_path, dtype=str, keep_default_na=False)
            self.catalog_df["train_clicks"] = (
                pd.to_numeric(self.catalog_df["train_clicks"], errors="coerce").fillna(0).astype(int)
            )
            self.embeddings, emb_ids = SentenceEmbeddingEncoder.load_embeddings(processed_dir)
            if emb_ids != self.catalog_df["news_id"].tolist():
                raise ValueError("Cached embeddings do not match catalog.csv order.")

            self.encoder: Optional[SentenceEmbeddingEncoder] = SentenceEmbeddingEncoder(
                model_name=self.encoder_name,
                max_length=int(self.cfg["model"]["max_length"]),
            )
            try:
                self.encoder._load_model()
                self.live_query_encoder = True
            except Exception:
                self.encoder = None
                self.live_query_encoder = False

            splits_path = processed_dir / "splits.json"
            self.demo_users: Dict[str, Dict[str, Any]] = {}
            if splits_path.exists():
                with open(splits_path, "r", encoding="utf-8") as f:
                    self.splits = json.load(f)
                for rec in self.splits.get("test_warm", [])[:25]:
                    self.demo_users[rec["user_id"]] = {
                        "user_id": rec["user_id"],
                        "label": f"User {rec['user_id']}",
                        "history": rec["history"],
                    }
        else:
            # Instant preview mode using the Vietnamese sample dataset
            self.is_preview_mode = True
            self.dataset_mode = "vietnamese-sample-data"
            self.encoder_name = "LSA-SVD Fallback (Preview Mode)"
            self.catalog_df, self.embeddings, sample_users = load_sample_catalog_and_embeddings()
            self.encoder = None
            self.live_query_encoder = False
            self.demo_users = {u["user_id"]: u for u in sample_users}

        self.id_to_row: Dict[str, Dict[str, Any]] = {}
        self.live_cache: Dict[str, Dict[str, Any]] = {}
        self.web_match_cache: Dict[str, List[Dict[str, Any]]] = {}
        self._refresh_lookup()

        model_cfg = self.cfg["model"]
        cold_cfg = self.cfg["cold_start"]
        self.baseline = TfidfRecommender(
            catalog_df=self.catalog_df,
            max_features=int(model_cfg["tfidf_max_features"]),
            ngram_range=tuple(model_cfg["tfidf_ngram_range"]),
            recency_decay=float(model_cfg["recency_decay"]),
        )
        self.neural = NeuralContentRecommender(
            catalog_df=self.catalog_df,
            item_embeddings=self.embeddings,
            encoder=self.encoder,
            recency_decay=float(model_cfg["recency_decay"]),
            default_mmr_lambda=float(model_cfg["mmr_lambda"]),
            popularity_weight=float(cold_cfg["popularity_weight"]),
        )
        self.cold_handler = ColdStartHandler(
            recommender=self.neural,
            popularity_weight=float(cold_cfg["popularity_weight"]),
            mmr_lambda=float(cold_cfg["mmr_lambda"]),
        )

        self.metrics_summary: Dict[str, Any] = {}
        self.compute_or_load_metrics(force=False)

    def compute_or_load_metrics(self, force: bool = False) -> Dict[str, Any]:
        """Load existing evaluation report or automatically run benchmark on the current dataset."""
        metrics_file = Path(self.cfg["evaluation"]["reports_dir"]) / "metrics_summary.json"
        if not force and metrics_file.exists():
            try:
                with open(metrics_file, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict) and (loaded.get("test_warm") or loaded.get("validation_warm")):
                    self.metrics_summary = loaded
                    return self.metrics_summary
            except Exception:
                pass

        if self.splits and (self.splits.get("test_warm") or self.splits.get("val_warm")):
            result = run_benchmark(
                catalog_df=self.catalog_df,
                item_embeddings=self.neural.item_embeddings,
                splits=self.splits,
                cfg=self.cfg,
                persist_reports=True,
                meta={
                    "source": "processed_dataset",
                    "dataset_mode": self.dataset_mode,
                    "encoder_name": self.encoder_name,
                },
            )
        else:
            _, preview_splits = build_eval_splits_from_catalog(
                catalog_df=self.catalog_df,
                min_user_history=int(self.cfg["data"]["min_user_history"]),
                val_ratio=float(self.cfg["data"]["val_ratio"]),
                max_eval_users=60,
                cold_start_eval_users=24,
                seed=int(self.cfg["project"]["seed"]),
            )
            result = run_benchmark(
                catalog_df=self.catalog_df,
                item_embeddings=self.neural.item_embeddings,
                splits=preview_splits,
                cfg=self.cfg,
                persist_reports=False,
                meta={
                    "source": "sample_preview",
                    "dataset_mode": self.dataset_mode,
                    "encoder_name": self.encoder_name,
                },
            )

        self.metrics_summary = result["summary"]
        return self.metrics_summary

    def _refresh_lookup(self) -> None:
        self.id_to_row = self.catalog_df.set_index("news_id").to_dict(orient="index")

    def to_card(self, news_id: str, score: float, reason: str) -> ArticleCard:
        row = self.id_to_row[news_id]
        title = str(row.get("title", ""))
        raw_url = str(row.get("url", "")).strip()
        direct_url = raw_url if raw_url.startswith(("http://", "https://")) else ""
        web_check_url = direct_url or build_web_search_url(title)
        return ArticleCard(
            news_id=news_id,
            title=title,
            abstract=str(row.get("abstract", "")) or "Read the full article details.",
            category=str(row.get("category", "news")),
            subcategory=str(row.get("subcategory", "")),
            score=round(float(score), 4),
            reason=reason,
            train_clicks=int(row.get("train_clicks", 0)),
            url=direct_url,
            web_check_url=web_check_url,
            has_direct_url=bool(direct_url),
        )

    def to_live_card(self, item: Dict[str, Any], score: float, reason: str) -> ArticleCard:
        raw_url = str(item.get("url", "")).strip()
        direct_url = raw_url if raw_url.startswith(("http://", "https://")) else ""
        web_check_url = direct_url or build_web_search_url(item["title"])
        return ArticleCard(
            news_id=item["news_id"],
            title=item["title"],
            abstract=item["abstract"],
            category=item.get("category", "world"),
            subcategory=item.get("subcategory", "live"),
            score=round(float(score), 4),
            reason=reason,
            train_clicks=0,
            url=direct_url,
            web_check_url=web_check_url,
            has_direct_url=bool(direct_url),
        )


_TOPIC_ALIAS_MAP: Dict[str, List[str]] = {
    "công nghệ": ["công nghệ", "cong nghe", "trí tuệ nhân tạo", "ai", "phần mềm", "chip", "bán dẫn", "robot", "an ninh mạng", "technology", "tech"],
    "tài chính": ["tài chính", "tai chinh", "kinh tế", "chứng khoán", "ngân hàng", "đầu tư", "lạm phát", "lãi suất", "fintech", "finance", "business", "market"],
    "thể thao": ["thể thao", "the thao", "bóng đá", "bong da", "bóng rổ", "quần vợt", "marathon", "đua xe", "sports", "sport", "football", "soccer"],
    "khoa học": ["khoa học", "khoa hoc", "vũ trụ", "vật lý", "lượng tử", "năng lượng", "khí hậu", "mặt trời", "science", "space", "physics", "solar"],
    "sức khỏe": ["sức khỏe", "suc khoe", "y tế", "y học", "dinh dưỡng", "bệnh", "vaccine", "giấc ngủ", "tâm lý", "health", "medicine"],
    "thế giới": ["thế giới", "the gioi", "chính sách", "quốc tế", "đô thị", "world", "politics", "global"],
    "giải trí": ["giải trí", "giai tri", "điện ảnh", "phim", "âm nhạc", "trò chơi", "game", "entertainment", "cinema", "music"],
    "đời sống": ["đời sống", "doi song", "du lịch", "kiến trúc", "gia đình", "ẩm thực", "lifestyle", "travel"],
    # Support reverse mapping when running the English MIND dataset
    "technology": ["technology", "tech", "ai", "software", "công nghệ", "trí tuệ nhân tạo", "chip"],
    "finance": ["finance", "business", "market", "markets", "economy", "tài chính", "kinh tế", "chứng khoán"],
    "sports": ["sports", "sport", "football", "soccer", "basketball", "thể thao", "bóng đá"],
    "science": ["science", "space", "physics", "climate", "solar", "khoa học", "vũ trụ"],
    "health": ["health", "medicine", "fitness", "nutrition", "sức khỏe", "y tế"],
    "world": ["world", "politics", "policy", "global", "thế giới"],
    "entertainment": ["entertainment", "movie", "cinema", "music", "gaming", "giải trí"],
    "lifestyle": ["lifestyle", "travel", "architecture", "food", "đời sống"],
}


def _infer_query_categories(query: str, available_categories: List[str]) -> List[str]:
    q_low = query.lower().strip()
    avail = {c.lower() for c in available_categories}
    matched: List[str] = []
    for cat, aliases in _TOPIC_ALIAS_MAP.items():
        if cat not in avail:
            continue
        for alias in aliases:
            if re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", q_low):
                matched.append(cat)
                break
    return matched


def _fetch_article_paragraphs(url: str, max_paragraphs: int = 8, timeout: int = 4) -> List[str]:
    """Best-effort extraction of readable paragraphs from an external article URL."""
    if not url or not url.startswith(("http://", "https://")):
        return []
    try:
        resp = requests.get(
            url,
            timeout=timeout,
            headers={"User-Agent": "Mozilla/5.0 (compatible; SemanticNewsRec/1.0)"},
        )
        resp.raise_for_status()
        content_type = resp.headers.get("content-type", "")
        if "html" not in content_type.lower():
            return []

        try:
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(resp.text, "html.parser")
            for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
                tag.decompose()
            raw_ps = [p.get_text(" ", strip=True) for p in soup.find_all("p")]
        except ImportError:
            raw_ps = [
                re.sub(r"<[^>]+>", " ", m).strip()
                for m in re.findall(r"<p[^>]*>(.*?)</p>", resp.text, flags=re.S | re.I)
            ]

        cleaned: List[str] = []
        for p in raw_ps:
            p = re.sub(r"\s+", " ", p).strip()
            if len(p) >= 45 and not p.lower().startswith(("cookie", "subscribe", "sign in", "javascript")):
                cleaned.append(p)
            if len(cleaned) >= max_paragraphs:
                break
        return cleaned
    except Exception:
        return []


def create_app() -> FastAPI:
    app = FastAPI(
        title="SemanticNewsRec API",
        description="Content-Based Recommender with Sentence Embeddings and Cold-Start Handling",
        version="1.0.0",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    state = RecommenderState()
    ui_dir = PROJECT_ROOT / "ui"
    slides_file = PROJECT_ROOT / "slides" / "index.html"

    @app.get("/", include_in_schema=False)
    def serve_index() -> FileResponse:
        return FileResponse(ui_dir / "index.html", headers={"Cache-Control": "no-store"})

    @app.get("/slides", include_in_schema=False)
    def serve_slides() -> FileResponse:
        if not slides_file.exists():
            raise HTTPException(status_code=404, detail="Slides not found.")
        return FileResponse(slides_file)

    if ui_dir.exists():
        app.mount("/static", StaticFiles(directory=str(ui_dir)), name="static")

    @app.get("/api/status", response_model=SystemStatusResponse)
    def get_status() -> SystemStatusResponse:
        cats = sorted(state.catalog_df["category"].unique().tolist())
        return SystemStatusResponse(
            dataset_mode=state.dataset_mode,
            encoder_name=state.encoder_name,
            catalog_size=len(state.catalog_df),
            categories=cats,
            live_query_encoder=state.live_query_encoder,
            metrics_available=bool(state.metrics_summary),
            metrics_summary=state.metrics_summary,
        )

    @app.post("/api/evaluate", response_model=SystemStatusResponse)
    def evaluate_now() -> SystemStatusResponse:
        """Recompute all evaluation metrics (Precision, NDCG, Coverage, Diversity)."""
        state.compute_or_load_metrics(force=True)
        return get_status()

    @app.get("/api/users", response_model=List[UserOption])
    def list_users() -> List[UserOption]:
        options: List[UserOption] = []
        for uid, udata in state.demo_users.items():
            cats = []
            for nid in udata["history"]:
                if nid in state.id_to_row:
                    c = state.id_to_row[nid]["category"]
                    if c not in cats:
                        cats.append(c)
            options.append(
                UserOption(
                    user_id=uid,
                    label=udata["label"],
                    history_count=len(udata["history"]),
                    top_categories=cats[:3],
                )
            )
        return options

    @app.post("/api/search", response_model=FeedResponse)
    def search_articles(req: SearchRequest) -> FeedResponse:
        t0 = time.perf_counter()
        use_neural = req.model_type == "transformer" and state.live_query_encoder
        cards: List[ArticleCard] = []
        rec_ids: List[str] = []
        avail_cats = state.catalog_df["category"].unique().tolist()
        matched_cats = _infer_query_categories(req.query, avail_cats)
        model_used = "Live Web News + Recommender Scoring"

        # 1. Exact retrieval within the existing catalog
        if req.search_scope in ("catalog", "hybrid"):
            if use_neural:
                recs = state.neural.search(req.query, top_k=req.top_k)
                min_score = 0.24
                model_used = f"Transformer ({state.encoder_name})"
            else:
                recs = state.baseline.search(req.query, top_k=req.top_k, allow_fuzzy=False)
                min_score = 0.08
                model_used = (
                    "TF-IDF Baseline"
                    if req.model_type == "baseline"
                    else "Catalog Topic & Semantic Search"
                )

            strong_recs = [r for r in recs if r.score >= min_score]
            seen_ids = {r.news_id for r in strong_recs}

            if matched_cats and len(strong_recs) < req.top_k:
                topic_cap = req.top_k if req.search_scope == "catalog" else max(2, req.top_k // 2)
                cat_df = state.catalog_df[state.catalog_df["category"].str.lower().isin(matched_cats)]
                cat_df = cat_df.sort_values("train_clicks", ascending=False)
                for row in cat_df.itertuples(index=False):
                    if len(strong_recs) >= topic_cap:
                        break
                    if row.news_id not in seen_ids:
                        strong_recs.append(
                            Recommendation(
                                news_id=row.news_id,
                                score=0.45,
                                reason=f'Topic match [{row.category}] for "{req.query.strip()}"',
                            )
                        )
                        seen_ids.add(row.news_id)

            rec_ids = [r.news_id for r in strong_recs[: req.top_k]]
            cards = [state.to_card(r.news_id, r.score, r.reason) for r in strong_recs[: req.top_k]]

        # 2. Expand to live web search if results are insufficient or Live Web mode is selected
        need_live = req.search_scope == "live" or (
            req.search_scope == "hybrid" and len(cards) < req.top_k
        )
        live_error = ""
        live_doc_vecs: Optional[np.ndarray] = None
        if need_live:
            try:
                live_items = fetch_live_news(req.query, max_items=req.top_k)
                if live_items:
                    texts = [f"{it['title']} {it['abstract']}" for it in live_items]
                    if state.live_query_encoder and state.encoder is not None:
                        q_vec = state.encoder.encode_texts([req.query], batch_size=1)[0]
                        doc_vecs = state.encoder.encode_texts(texts, batch_size=len(texts))
                        live_doc_vecs = doc_vecs
                        live_scores = (doc_vecs @ q_vec).tolist()
                        live_reason = f'Live Web News • Transformer match for "{req.query.strip()}"'
                    else:
                        from sklearn.feature_extraction.text import TfidfVectorizer
                        from sklearn.preprocessing import normalize
                        vec = TfidfVectorizer(ngram_range=(1, 2), analyzer="char_wb").fit([req.query] + texts)
                        q_m = vec.transform([req.query])
                        d_m = vec.transform(texts)
                        live_doc_vecs = normalize(d_m, norm="l2").toarray().astype(np.float32)
                        live_scores = d_m.dot(q_m.T).toarray().ravel().tolist()
                        live_reason = f'Live Web News • Ranked for "{req.query.strip()}"'

                    scored_live = sorted(
                        zip(live_items, live_scores, range(len(live_items))),
                        key=lambda pair: -pair[1],
                    )
                    live_cards = []
                    live_order: List[int] = []
                    for it, sc, orig_i in scored_live:
                        state.live_cache[it["news_id"]] = it
                        live_cards.append(state.to_live_card(it, max(float(sc), 0.15), live_reason))
                        live_order.append(orig_i)

                    if req.search_scope == "live":
                        cards = live_cards[: req.top_k]
                        live_order = live_order[: req.top_k]
                        model_used = "Live Web News + Recommender Scoring"
                    else:
                        seen_titles = {c.title.lower() for c in cards}
                        for lc in live_cards:
                            if lc.title.lower() not in seen_titles and len(cards) < req.top_k:
                                cards.append(lc)
                                seen_titles.add(lc.title.lower())
                        model_used = f"{model_used} + Live Web News"
            except Exception as exc:
                live_error = str(exc)

        if not cards and req.search_scope != "live":
            fallback_recs = state.baseline.search(req.query, top_k=req.top_k, allow_fuzzy=True)
            rec_ids = [r.news_id for r in fallback_recs]
            cards = [state.to_card(r.news_id, r.score, r.reason) for r in fallback_recs]
            if live_error:
                model_used = f"{model_used} (Offline fuzzy fallback)"

        if not cards and live_error and req.search_scope == "live":
            raise HTTPException(status_code=502, detail=f"Live search unavailable: {live_error}")

        valid_rec_ids = [cid for cid in rec_ids if cid in state.neural.id_to_idx]
        if len(valid_rec_ids) >= 2:
            div = intra_list_diversity(
                valid_rec_ids, state.neural.id_to_idx, state.neural.item_embeddings, len(valid_rec_ids)
            )
        elif req.search_scope == "live" and live_doc_vecs is not None and len(cards) >= 2:
            chosen_vecs = live_doc_vecs[: min(len(cards), len(live_doc_vecs))]
            sim_mat = chosen_vecs @ chosen_vecs.T
            n_c = len(chosen_vecs)
            div = float(np.triu(1.0 - sim_mat, k=1).sum()) / (n_c * (n_c - 1) / 2.0)
        else:
            div = 0.0
        elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
        return FeedResponse(
            mode="search",
            model_used=model_used,
            latency_ms=elapsed,
            intra_list_diversity=round(div, 4),
            items=cards[: req.top_k],
        )

    @app.post("/api/recommend", response_model=FeedResponse)
    def recommend_for_user(req: RecommendUserRequest) -> FeedResponse:
        if req.user_id not in state.demo_users:
            raise HTTPException(status_code=404, detail=f"Unknown user_id: {req.user_id}")

        t0 = time.perf_counter()
        history = state.demo_users[req.user_id]["history"]

        if req.model_type == "baseline":
            recs = state.baseline.recommend_for_user(history_ids=history, top_k=req.top_k)
            model_used = "TF-IDF + Cosine Baseline"
        else:
            recs = state.neural.recommend_for_user(
                history_ids=history,
                top_k=req.top_k,
                mmr_lambda=req.mmr_lambda,
            )
            model_used = f"Sentence Embeddings + MMR (λ={req.mmr_lambda:.2f})"

        rec_ids = [r.news_id for r in recs]
        div = intra_list_diversity(rec_ids, state.neural.id_to_idx, state.neural.item_embeddings, len(rec_ids))
        elapsed = round((time.perf_counter() - t0) * 1000.0, 2)

        history_cards = [
            state.to_card(nid, 1.0, "Previously read article")
            for nid in reversed(history[-6:])
            if nid in state.id_to_row
        ]
        return FeedResponse(
            mode="warm_user",
            model_used=model_used,
            latency_ms=elapsed,
            intra_list_diversity=round(div, 4),
            items=[state.to_card(r.news_id, r.score, r.reason) for r in recs],
            history=history_cards,
        )

    @app.post("/api/cold-start", response_model=FeedResponse)
    def cold_start_recommend(req: ColdStartRequest) -> FeedResponse:
        t0 = time.perf_counter()
        query_text = (req.interest_query or "").strip()
        if query_text and not state.live_query_encoder:
            # Build pseudo-semantic query vector from matching catalog items + selected categories
            q_hits = state.baseline.search(query_text, top_k=5, allow_fuzzy=True)
            hit_vecs = [
                state.neural.item_embeddings[state.neural.id_to_idx[r.news_id]]
                for r in q_hits
                if r.news_id in state.neural.id_to_idx
            ]
            cat_vec = state.cold_handler.build_cold_start_vector(
                preferred_categories=req.preferred_categories, interest_query=""
            )
            parts = []
            if cat_vec is not None:
                parts.append(cat_vec)
            if hit_vecs:
                parts.append(np.mean(hit_vecs, axis=0))
            if parts:
                comb = np.mean(parts, axis=0)
                norm = float(np.linalg.norm(comb))
                comb = (comb / norm).astype(np.float32) if norm > 1e-12 else comb
                topics_label = ", ".join(req.preferred_categories)
                reason = (
                    f'Cold-start: Matches topics [{topics_label}] & "{query_text}"'
                    if topics_label
                    else f'Cold-start: Matches interest "{query_text}"'
                )
                recs = state.neural.recommend_from_vector(
                    query_vec=comb,
                    top_k=req.top_k,
                    mmr_lambda=req.mmr_lambda,
                    popularity_blend=float(state.cfg["cold_start"]["popularity_weight"]),
                    reason_text=reason,
                )
                model_used = f"Interest-Based Cold-Start + MMR (λ={req.mmr_lambda:.2f})"
            else:
                recs = state.cold_handler.recommend(
                    preferred_categories=req.preferred_categories,
                    top_k=req.top_k,
                    mmr_lambda=req.mmr_lambda,
                )
                model_used = f"Topic-Based Cold-Start + MMR (λ={req.mmr_lambda:.2f})"
        else:
            recs = state.cold_handler.recommend(
                preferred_categories=req.preferred_categories,
                interest_query=query_text,
                top_k=req.top_k,
                mmr_lambda=req.mmr_lambda,
            )
            model_used = f"Topic-Based Cold-Start + MMR (λ={req.mmr_lambda:.2f})"

        rec_ids = [r.news_id for r in recs]
        div = intra_list_diversity(rec_ids, state.neural.id_to_idx, state.neural.item_embeddings, len(rec_ids))
        elapsed = round((time.perf_counter() - t0) * 1000.0, 2)

        return FeedResponse(
            mode="cold_start",
            model_used=model_used,
            latency_ms=elapsed,
            intra_list_diversity=round(div, 4),
            items=[state.to_card(r.news_id, r.score, r.reason) for r in recs],
        )

    @app.post("/api/items", response_model=ArticleCard)
    def add_new_item(req: AddArticleRequest) -> ArticleCard:
        """Demonstrate Item Cold-Start by indexing a brand-new article on the fly."""
        new_id = f"NEW_{len(state.catalog_df) + 1:05d}"
        clean_url = req.url.strip()
        if clean_url and not clean_url.startswith(("http://", "https://")):
            clean_url = ""

        if state.live_query_encoder:
            added = state.neural.add_new_item(
                news_id=new_id,
                title=req.title,
                abstract=req.abstract,
                category=req.category.lower().strip(),
                subcategory=req.subcategory.lower().strip(),
                url=clean_url,
            )
            if not added:
                raise HTTPException(status_code=400, detail="Could not encode new article.")
        else:
            # Offline preview fallback: project via category centroid
            cat_key = req.category.lower().strip()
            base_vec = state.neural.category_centroids.get(
                cat_key, state.neural.item_embeddings.mean(axis=0)
            )
            norm = float(np.linalg.norm(base_vec))
            emb = (base_vec / norm).astype(np.float32) if norm > 1e-12 else base_vec
            new_row = pd.DataFrame(
                [
                    {
                        "news_id": new_id,
                        "category": cat_key,
                        "subcategory": req.subcategory.lower().strip(),
                        "title": req.title,
                        "abstract": req.abstract,
                        "url": clean_url,
                        "text": f"[{cat_key}] {req.title} {req.abstract}",
                        "train_clicks": 0,
                    }
                ]
            )
            state.neural.catalog_df = pd.concat([state.neural.catalog_df, new_row], ignore_index=True)
            state.neural.news_ids.append(new_id)
            state.neural.id_to_idx[new_id] = len(state.neural.news_ids) - 1
            state.neural.item_embeddings = np.vstack([state.neural.item_embeddings, emb[None, :]]).astype(np.float32)
            state.neural.popularity_scores = np.append(state.neural.popularity_scores, np.float32(0.0))
            state.neural.refresh_category_centroid(cat_key)

        state.catalog_df = state.neural.catalog_df
        state.embeddings = state.neural.item_embeddings
        state._refresh_lookup()
        # Keep TF-IDF baseline synchronized
        state.baseline = TfidfRecommender(
            catalog_df=state.catalog_df,
            max_features=int(state.cfg["model"]["tfidf_max_features"]),
            ngram_range=tuple(state.cfg["model"]["tfidf_ngram_range"]),
            recency_decay=float(state.cfg["model"]["recency_decay"]),
        )
        return state.to_card(new_id, 1.0, "Newly added article (Cold-Start)")

    @app.get("/api/article/{news_id}", response_model=ArticleDetailResponse)
    def get_article_detail(news_id: str, fetch_web: bool = True) -> ArticleDetailResponse:
        """Return article details, extracted web content (if available), and related articles."""
        if news_id in state.id_to_row:
            card = state.to_card(news_id, 1.0, "Currently viewing")
            recs = state.neural.recommend_for_user(
                history_ids=[news_id],
                top_k=4,
                exclude_ids=[news_id],
                mmr_lambda=0.80,
            )
            related = [state.to_card(r.news_id, r.score, r.reason) for r in recs]
        elif news_id in state.live_cache:
            item = state.live_cache[news_id]
            card = state.to_live_card(item, 1.0, "Live web news")
            rel_recs = (
                state.neural.search(card.title, top_k=4)
                if state.live_query_encoder
                else state.baseline.search(card.title, top_k=4, allow_fuzzy=True)
            )
            related = [state.to_card(r.news_id, r.score, r.reason) for r in rel_recs]
        else:
            raise HTTPException(status_code=404, detail=f"Article not found: {news_id}")

        paragraphs: List[str] = []
        fetched_from_web = False
        if fetch_web and card.url:
            paragraphs = _fetch_article_paragraphs(card.url)
            fetched_from_web = len(paragraphs) > 0

        web_matches: List[ArticleCard] = []
        if fetch_web and not card.has_direct_url:
            if news_id not in state.web_match_cache:
                state.web_match_cache[news_id] = find_matching_web_articles(card.title, max_items=3, timeout=4)
            for match in state.web_match_cache[news_id]:
                state.live_cache[match["news_id"]] = match
                web_matches.append(
                    state.to_live_card(match, 0.9, f"Web Verification • {match.get('source_label', 'RSS')}")
                )

        if not paragraphs:
            paragraphs = [card.abstract]

        return ArticleDetailResponse(
            article=card,
            paragraphs=paragraphs,
            related_items=related,
            web_matches=web_matches,
            fetched_from_web=fetched_from_web,
        )

    @app.post("/api/users/{user_id}/history", response_model=UserOption)
    def append_user_history(user_id: str, req: AddHistoryRequest) -> UserOption:
        """Record an article read into a user's session history to update recommendations live."""
        if user_id not in state.demo_users:
            raise HTTPException(status_code=404, detail=f"Unknown user_id: {user_id}")
        if req.news_id not in state.id_to_row:
            raise HTTPException(status_code=404, detail=f"Article not in catalog: {req.news_id}")

        hist = state.demo_users[user_id]["history"]
        if req.news_id in hist:
            hist.remove(req.news_id)
        hist.append(req.news_id)

        cats: List[str] = []
        for nid in hist:
            if nid in state.id_to_row:
                c = state.id_to_row[nid]["category"]
                if c not in cats:
                    cats.append(c)
        return UserOption(
            user_id=user_id,
            label=state.demo_users[user_id]["label"],
            history_count=len(hist),
            top_categories=cats[:3],
        )

    return app


app = create_app()
