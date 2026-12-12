"""Build the Vietnamese news dataset (VnExpress RSS + curated articles) and Train/Val/Test splits."""

import json
from pathlib import Path
import random
from typing import Any, Dict, List, Set

import pandas as pd
import requests

from src.data.live_search import parse_news_rss
from src.data.sample_data import SAMPLE_ARTICLES


VNEXPRESS_FEEDS: Dict[str, str] = {
    "công nghệ": "https://vnexpress.net/rss/khoa-hoc-cong-nghe.rss",
    "tài chính": "https://vnexpress.net/rss/kinh-doanh.rss",
    "thể thao": "https://vnexpress.net/rss/the-thao.rss",
    "khoa học": "https://vnexpress.net/rss/khoa-hoc.rss",
    "sức khỏe": "https://vnexpress.net/rss/suc-khoe.rss",
    "thế giới": "https://vnexpress.net/rss/the-gioi.rss",
    "giải trí": "https://vnexpress.net/rss/giai-tri.rss",
    "đời sống": "https://vnexpress.net/rss/gia-dinh.rss",
}


def fetch_vnexpress_catalog(max_per_category: int = 60, timeout: int = 8) -> List[Dict[str, Any]]:
    """Fetch public Vietnamese news from VnExpress RSS categories."""
    collected: List[Dict[str, Any]] = []
    seen_titles: Set[str] = set()
    headers = {"User-Agent": "Mozilla/5.0 (compatible; SemanticNewsRec/1.0)"}

    counter = 1
    for category, url in VNEXPRESS_FEEDS.items():
        try:
            resp = requests.get(url, timeout=timeout, headers=headers)
            resp.raise_for_status()
            items = parse_news_rss(resp.text, max_items=max_per_category, default_category=category)
            for it in items:
                title_key = it["title"].lower()
                if title_key in seen_titles:
                    continue
                seen_titles.add(title_key)
                collected.append(
                    {
                        "news_id": f"VNE{counter:04d}",
                        "category": category,
                        "subcategory": "vnexpress",
                        "title": it["title"],
                        "abstract": it["abstract"],
                        "url": it["url"],
                        "train_clicks": random.randint(120, 520),
                    }
                )
                counter += 1
        except Exception as exc:
            print(f"[vietnamese_dataset] Skipping RSS {category} ({exc})")
    return collected


def build_eval_splits_from_catalog(
    catalog_df: pd.DataFrame,
    min_user_history: int = 3,
    val_ratio: float = 0.5,
    max_eval_users: int = 120,
    cold_start_eval_users: int = 40,
    seed: int = 42,
) -> tuple[Dict[str, List[str]], Dict[str, List[Dict[str, Any]]]]:
    """Build Warm/Cold evaluation user sets and Validation/Test splits from the catalog."""
    rng = random.Random(seed)
    cat_to_ids: Dict[str, List[str]] = {
        str(cat): grp["news_id"].tolist()
        for cat, grp in catalog_df.groupby("category")
    }
    categories = sorted(cat_to_ids.keys())

    all_eval_warm: List[Dict[str, Any]] = []
    all_eval_cold: List[Dict[str, Any]] = []
    train_profiles: Dict[str, List[str]] = {}

    if not categories:
        return train_profiles, {"val_warm": [], "val_cold": [], "test_warm": [], "test_cold": []}

    num_warm = min(max_eval_users, max(24, len(catalog_df) // 2))
    for i in range(num_warm):
        primary_cat = categories[i % len(categories)]
        pool = list(cat_to_ids[primary_cat])
        if len(pool) < min_user_history + 2 and len(categories) > 1:
            second_cat = categories[(i + 1) % len(categories)]
            for nid in cat_to_ids[second_cat]:
                if nid not in pool:
                    pool.append(nid)
        rng.shuffle(pool)
        split_pt = max(min_user_history, min(len(pool) - 1, min_user_history + 2))
        hist = pool[:split_pt]
        pos = pool[split_pt : split_pt + 2]
        if not pos:
            continue
        uid = f"VN_USER_{i+1:03d}"
        train_profiles[uid] = hist
        all_eval_warm.append(
            {
                "user_id": uid,
                "history": hist,
                "positives": pos,
                "candidates": [],
            }
        )

    num_cold = min(cold_start_eval_users, max(12, len(catalog_df) // 3))
    for j in range(num_cold):
        target_cat = categories[j % len(categories)]
        pool = list(cat_to_ids[target_cat])
        rng.shuffle(pool)
        pos = pool[:2]
        if not pos:
            continue
        all_eval_cold.append(
            {
                "user_id": f"VN_COLD_{j+1:03d}",
                "history": [],
                "positives": pos,
                "candidates": [],
            }
        )

    val_warm_cut = max(1, int(len(all_eval_warm) * val_ratio)) if all_eval_warm else 0
    val_cold_cut = max(1, int(len(all_eval_cold) * val_ratio)) if all_eval_cold else 0

    splits = {
        "val_warm": all_eval_warm[:val_warm_cut],
        "val_cold": all_eval_cold[:val_cold_cut],
        "test_warm": all_eval_warm[val_warm_cut:],
        "test_cold": all_eval_cold[val_cold_cut:],
    }
    return train_profiles, splits


def build_vietnamese_dataset(
    processed_dir: str | Path,
    min_user_history: int = 3,
    val_ratio: float = 0.5,
    max_eval_users: int = 120,
    cold_start_eval_users: int = 40,
    seed: int = 42,
    fetch_rss: bool = True,
) -> Dict[str, Any]:
    """Create the Vietnamese catalog and leak-free Train / Validation / Test splits."""
    out_path = Path(processed_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    rows: List[Dict[str, Any]] = []
    seen_titles: Set[str] = set()

    if fetch_rss:
        rss_rows = fetch_vnexpress_catalog()
        for r in rss_rows:
            seen_titles.add(r["title"].lower())
            rows.append(r)

    # Always include the curated Vietnamese articles to ensure sufficient coverage across all categories
    for art in SAMPLE_ARTICLES:
        if art["title"].lower() not in seen_titles:
            rows.append(
                {
                    "news_id": art["news_id"],
                    "category": art["category"],
                    "subcategory": art["subcategory"],
                    "title": art["title"],
                    "abstract": art["abstract"],
                    "url": "",
                    "train_clicks": art["train_clicks"],
                }
            )
            seen_titles.add(art["title"].lower())

    catalog_df = pd.DataFrame(rows)
    catalog_df["text"] = catalog_df.apply(
        lambda r: f"[{r['category']} - {r['subcategory']}] {r['title']} {r['abstract']}",
        axis=1,
    )
    catalog_df = catalog_df.sort_values(
        ["train_clicks", "news_id"], ascending=[False, True]
    ).reset_index(drop=True)

    train_profiles, splits = build_eval_splits_from_catalog(
        catalog_df=catalog_df,
        min_user_history=min_user_history,
        val_ratio=val_ratio,
        max_eval_users=max_eval_users,
        cold_start_eval_users=cold_start_eval_users,
        seed=seed,
    )

    catalog_df.to_csv(out_path / "catalog.csv", index=False)
    with open(out_path / "train_profiles.json", "w", encoding="utf-8") as f:
        json.dump(train_profiles, f, ensure_ascii=False, indent=2)
    with open(out_path / "splits.json", "w", encoding="utf-8") as f:
        json.dump(splits, f, ensure_ascii=False, indent=2)

    stats = {
        "dataset": "vietnamese-news",
        "catalog_items": int(len(catalog_df)),
        "num_categories": int(catalog_df["category"].nunique()),
        "top_categories": catalog_df["category"].value_counts().to_dict(),
        "val_warm_users": int(len(splits["val_warm"])),
        "val_cold_users": int(len(splits["val_cold"])),
        "test_warm_users": int(len(splits["test_warm"])),
        "test_cold_users": int(len(splits["test_cold"])),
    }
    with open(out_path / "dataset_stats.json", "w", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False, indent=2)

    print("[vietnamese_dataset] Vietnamese dataset statistics:")
    for k, v in stats.items():
        print(f"  - {k}: {v}")
    return stats
