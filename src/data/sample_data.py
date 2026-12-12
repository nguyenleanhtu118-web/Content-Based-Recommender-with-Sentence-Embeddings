"""English sample news dataset for UI preview and catalog initialization."""

from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import normalize


SAMPLE_ARTICLES: List[Dict[str, Any]] = [
    {"news_id": "VN001", "category": "technology", "subcategory": "artificial intelligence", "title": "Open-source large language models run smoothly on laptops and smartphones", "abstract": "Research teams release lightweight transformer architectures that handle complex reasoning directly on personal devices without cloud connectivity.", "train_clicks": 420},
    {"news_id": "VN002", "category": "technology", "subcategory": "semiconductors", "title": "Semiconductor giants expand 2nm chip fabs to meet AI server demand", "abstract": "Leading foundries announce multi-billion-dollar investments to resolve advanced packaging bottlenecks for artificial intelligence accelerators.", "train_clicks": 380},
    {"news_id": "VN003", "category": "technology", "subcategory": "cybersecurity", "title": "Zero-Trust security architecture widely deployed across hospital systems", "abstract": "Healthcare facilities adopt continuous authentication and electronic medical record encryption to prevent ransomware attacks.", "train_clicks": 265},
    {"news_id": "VN004", "category": "technology", "subcategory": "robotics", "title": "Autonomous robots with computer vision cut warehouse sorting time by 40%", "abstract": "Logistics companies combine multimodal recognition models with smart grippers to automatically handle diverse packages.", "train_clicks": 240},
    {"news_id": "VN005", "category": "technology", "subcategory": "software", "title": "Rust language grows rapidly in cloud infrastructure thanks to memory safety", "abstract": "Engineering teams migrate low-latency storage services and proxies to Rust to eliminate memory leak bugs.", "train_clicks": 295},
    {"news_id": "VN006", "category": "technology", "subcategory": "data", "title": "Vector databases combined with semantic search boost enterprise virtual assistant accuracy", "abstract": "Hybrid retrieval architectures combining dense embeddings and keyword search significantly reduce information hallucinations.", "train_clicks": 360},
    {"news_id": "VN007", "category": "finance", "subcategory": "markets", "title": "Central bank maintains flexible interest rate guidance as inflation gradually cools", "abstract": "Bond yields stabilize after monetary policy meeting minutes note a balanced labor market.", "train_clicks": 460},
    {"news_id": "VN008", "category": "finance", "subcategory": "investing", "title": "Long-term investment funds step up capital allocation to power grids and clean energy", "abstract": "Pension fund portfolios prioritize power transmission projects and large-scale battery storage systems for sustainable cash flow.", "train_clicks": 310},
    {"news_id": "VN009", "category": "finance", "subcategory": "fintech", "title": "Instant cross-border payment networks lower transfer fees for export businesses", "abstract": "New digital payment corridors directly connect regional clearing systems, cutting transaction processing times to seconds.", "train_clicks": 215},
    {"news_id": "VN010", "category": "finance", "subcategory": "business", "title": "Cloud software companies report strong contract renewal rates", "abstract": "Quarterly financial reports show enterprise customers prioritizing the consolidation of data analytics tools onto a single platform.", "train_clicks": 275},
    {"news_id": "VN011", "category": "finance", "subcategory": "macroeconomics", "title": "Industrial PMI rebounds as electronics supply chains stabilize", "abstract": "Surveys across industrial parks record steady growth in export orders and slightly lower raw material input costs.", "train_clicks": 205},
    {"news_id": "VN012", "category": "sports", "subcategory": "basketball", "title": "Three-point shooting tactics and spatial data analytics shape the Playoffs", "abstract": "Professional basketball coaching staffs use player-tracking systems to optimize shooting angles.", "train_clicks": 440},
    {"news_id": "VN013", "category": "sports", "subcategory": "football", "title": "High-pressing tactics continue to dominate the European championship quarterfinals", "abstract": "Young academy graduates sustain continuous high-intensity sprinting throughout ninety minutes of play.", "train_clicks": 395},
    {"news_id": "VN014", "category": "sports", "subcategory": "tennis", "title": "Sports biomechanics helps tennis players reduce shoulder injuries on hard courts", "abstract": "High-speed motion capture technology supports serve technique adjustments and recovery schedules ahead of the Grand Slam season.", "train_clicks": 190},
    {"news_id": "VN015", "category": "sports", "subcategory": "athletics", "title": "Carbon-plated running shoes and high-altitude training push marathon times near two hours", "abstract": "Exercise physiologists analyze improvements in oxygen consumption efficiency alongside technical regulations for competition footwear.", "train_clicks": 230},
    {"news_id": "VN016", "category": "sports", "subcategory": "motorsport", "title": "Hybrid engine efficiency becomes decisive for wet-weather racing strategy", "abstract": "Race engineers balance battery energy recovery modes and tire wear on slippery track surfaces.", "train_clicks": 210},
    {"news_id": "VN017", "category": "science", "subcategory": "energy", "title": "Next-generation perovskite solar cells surpass 33 percent conversion efficiency", "abstract": "Materials scientists improve moisture-resistant coatings to extend the operational lifespan of rooftop solar panels.", "train_clicks": 350},
    {"news_id": "VN018", "category": "science", "subcategory": "space", "title": "Infrared telescope detects signs of water vapor on temperate exoplanet", "abstract": "Atmospheric spectroscopy analysis reveals key clues about the formation of rocky planets outside the Solar System.", "train_clicks": 410},
    {"news_id": "VN019", "category": "science", "subcategory": "quantum physics", "title": "Quantum error correction experiment lowers qubit error rates below threshold", "abstract": "Modular superconducting processors demonstrate real-time error decoding across entangled qubit arrays.", "train_clicks": 325},
    {"news_id": "VN020", "category": "science", "subcategory": "oceanography", "title": "Autonomous underwater fleet maps deep ocean temperatures for climate forecasting", "abstract": "Sensor-equipped vehicles continuously transmit salinity and ocean current data back to meteorological research centers.", "train_clicks": 180},
    {"news_id": "VN021", "category": "health", "subcategory": "medicine", "title": "Personalized mRNA cancer vaccine shows promising results in phase three trials", "abstract": "Combination therapy using tumor-specific antigens and checkpoint inhibitors significantly reduces disease recurrence rates.", "train_clicks": 430},
    {"news_id": "VN022", "category": "health", "subcategory": "nutrition", "title": "Sleep study highlights benefits of maintaining consistent daily meal windows", "abstract": "Clinical nutritionists observe links between stable circadian rhythms, insulin sensitivity, and blood pressure.", "train_clicks": 340},
    {"news_id": "VN023", "category": "health", "subcategory": "mental health", "title": "Cognitive behavioral therapy apps expand access to mental health care", "abstract": "Controlled trials show mobile-guided exercises paired with clinician consultations deliver lasting anxiety reduction.", "train_clicks": 250},
    {"news_id": "VN024", "category": "health", "subcategory": "fitness", "title": "Moderate aerobic exercise combined with resistance training boosts cardiovascular longevity", "abstract": "Sports cardiologists recommend balanced weekly workout schedules to preserve muscle mass and improve endurance.", "train_clicks": 285},
    {"news_id": "VN025", "category": "world", "subcategory": "policy", "title": "International summit agrees on safety and transparency testing standards for AI models", "abstract": "Regulators and research institutes from multiple countries establish a shared evaluation framework for AI model reliability.", "train_clicks": 370},
    {"news_id": "VN026", "category": "world", "subcategory": "energy", "title": "Subsea power cables linking offshore wind farms help balance winter grid loads", "abstract": "High-voltage undersea transmission lines enable neighboring countries to share surplus renewable electricity.", "train_clicks": 245},
    {"news_id": "VN027", "category": "world", "subcategory": "urbanism", "title": "Cities convert old railway corridors into tree-lined green cycling routes", "abstract": "Green urban planning helps lower summer street surface temperatures and reduce rush-hour private car traffic.", "train_clicks": 225},
    {"news_id": "VN028", "category": "entertainment", "subcategory": "cinema", "title": "Independent animation studios blend 2D and 3D graphics for theatrical releases", "abstract": "Directors combine traditional hand-drawn strokes with real-time lighting tools to create a distinctive visual style.", "train_clicks": 290},
    {"news_id": "VN029", "category": "entertainment", "subcategory": "music", "title": "Spatial audio technology vividly recreates live concert acoustics at home", "abstract": "Audio engineers use omnidirectional capture systems to preserve natural hall reverberation for headphone listeners.", "train_clicks": 195},
    {"news_id": "VN030", "category": "entertainment", "subcategory": "gaming", "title": "Branching-narrative RPGs win big at independent games festival", "abstract": "Small studios stand out with deep interactive dialogue systems and flexible environmental physics.", "train_clicks": 315},
    {"news_id": "VN031", "category": "lifestyle", "subcategory": "travel", "title": "Overnight mountain train travel attracts young travelers seeking green experiences", "abstract": "Upgraded private sleeper cabins offer sunrise journeys along scenic heritage railway routes.", "train_clicks": 260},
    {"news_id": "VN032", "category": "lifestyle", "subcategory": "architecture", "title": "Mid-rise mass timber apartments speed up construction and lower emissions", "abstract": "Structural engineers test fire-resistant cross-laminated timber beams for eco-friendly urban housing projects.", "train_clicks": 220},
    {"news_id": "VN033", "category": "sports", "subcategory": "football", "title": "Vietnam national team prepares young squad for Asian Cup qualifiers", "abstract": "The head coach prioritizes players with strong fitness foundations and fast transition play between lines.", "train_clicks": 405},
    {"news_id": "VN034", "category": "technology", "subcategory": "digital transformation", "title": "Virtual assistant helps citizens look up online public administrative procedures", "abstract": "Semantic Q&A systems help residents find the right forms and filing instructions within seconds.", "train_clicks": 335},
    {"news_id": "VN035", "category": "finance", "subcategory": "stocks", "title": "Retail investor inflows return to technology and consumer retail stocks", "abstract": "Market liquidity improves markedly in the weekend session on expectations of next-quarter earnings growth.", "train_clicks": 355},
    {"news_id": "VN036", "category": "health", "subcategory": "preventive care", "title": "Regular checkups and early screening tests help reduce long-term treatment costs", "abstract": "Doctors advise adults to monitor blood sugar, cholesterol, and blood pressure at least once a year.", "train_clicks": 270},
]

SAMPLE_USERS: List[Dict[str, Any]] = [
    {"user_id": "nguoi_dung_cong_nghe", "label": "Tech & AI Reader", "history": ["VN001", "VN002", "VN005", "VN006", "VN034"]},
    {"user_id": "nha_dau_tu_tai_chinh", "label": "Finance & Economy Investor", "history": ["VN007", "VN008", "VN010", "VN011", "VN035"]},
    {"user_id": "nguoi_yeu_the_thao", "label": "Sports Fan", "history": ["VN012", "VN013", "VN015", "VN024", "VN033"]},
    {"user_id": "doc_gia_khoa_hoc_suc_khoe", "label": "Science & Health Reader", "history": ["VN017", "VN018", "VN021", "VN022", "VN036"]},
    {"user_id": "doc_gia_da_chu_de", "label": "Multi-topic Reader", "history": ["VN004", "VN013", "VN027", "VN028", "VN031"]},
]


def load_sample_catalog_and_embeddings() -> Tuple[pd.DataFrame, np.ndarray, List[Dict[str, Any]]]:
    """Create English sample news DataFrame, fallback LSA embeddings, and sample user list."""
    df = pd.DataFrame(SAMPLE_ARTICLES)
    df["url"] = ""
    df["text"] = df.apply(
        lambda r: f"[{r['category']} - {r['subcategory']}] {r['title']} {r['abstract']}",
        axis=1,
    )

    vectorizer = TfidfVectorizer(ngram_range=(1, 2), token_pattern=r"(?u)\b\w+\b")
    tfidf = vectorizer.fit_transform(df["text"].tolist())
    n_comp = min(28, tfidf.shape[0] - 1, tfidf.shape[1] - 1)
    svd = TruncatedSVD(n_components=n_comp, random_state=42)
    dense = svd.fit_transform(tfidf)
    dense = normalize(dense, norm="l2").astype(np.float32)
    return df, dense, SAMPLE_USERS
