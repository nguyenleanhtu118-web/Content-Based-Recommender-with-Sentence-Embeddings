"""Live English news and web search via Google News RSS, Bing News RSS, Yahoo News RSS, and Hacker News."""

import hashlib
import html
import re
from typing import Any, Dict, List
from urllib.parse import quote_plus
import xml.etree.ElementTree as ET

import requests


_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _clean_html(raw_text: str) -> str:
    """Strip HTML tags and normalize whitespace from RSS descriptions."""
    unescaped = html.unescape(raw_text or "")
    stripped = _TAG_RE.sub(" ", unescaped)
    return _WS_RE.sub(" ", stripped).strip()


def parse_news_rss(xml_content: str, max_items: int = 12, default_category: str = "world") -> List[Dict[str, Any]]:
    """Parse RSS XML from Google News, VnExpress, or Bing News into a normalized list of articles."""
    if not xml_content or not xml_content.strip():
        return []

    root = ET.fromstring(xml_content)
    items: List[Dict[str, Any]] = []

    for node in root.findall(".//item")[:max_items]:
        raw_title = (node.findtext("title") or "").strip()
        link = (node.findtext("link") or "").strip()
        raw_desc = (node.findtext("description") or "").strip()
        source = (node.findtext("source") or "").strip()
        pub_date = (node.findtext("pubDate") or "").strip()

        title = raw_title
        if " - " in raw_title:
            parts = raw_title.rsplit(" - ", 1)
            if len(parts[0]) > 12:
                title = parts[0].strip()
                if not source:
                    source = parts[1].strip()
        source = source or "Live News"

        abstract = _clean_html(raw_desc)
        if not abstract or abstract == title:
            abstract = f"Source: {source}" + (f" ({pub_date})" if pub_date else ".")

        if not title:
            continue

        digest = hashlib.md5(f"{title}|{link}".encode("utf-8")).hexdigest()[:8].upper()
        items.append(
            {
                "news_id": f"LIVE_{digest}",
                "category": default_category,
                "subcategory": source.lower()[:32],
                "title": title,
                "abstract": abstract,
                "url": link,
                "train_clicks": 0,
                "source_label": source,
            }
        )
    return items


parse_google_news_rss = parse_news_rss


def build_web_search_url(query: str) -> str:
    """Build a public Google News search URL for any article."""
    clean = _WS_RE.sub(" ", (query or "").strip())
    if not clean:
        return "https://news.google.com/?hl=en-US&gl=US&ceid=US:en"
    encoded = quote_plus(clean)
    return f"https://news.google.com/search?q={encoded}&hl=en-US&gl=US&ceid=US:en"


def _fetch_hn_stories(query: str, max_items: int = 6, timeout: int = 6) -> List[Dict[str, Any]]:
    """Fetch matching English tech/news stories from Hacker News Algolia API."""
    encoded_q = quote_plus(query)
    url = f"https://hn.algolia.com/api/v1/search?query={encoded_q}&tags=story&hitsPerPage={max_items}"
    resp = requests.get(url, timeout=timeout, headers={"User-Agent": "Mozilla/5.0 (compatible; SemanticNewsRec/1.0)"})
    resp.raise_for_status()
    data = resp.json()
    items: List[Dict[str, Any]] = []
    for hit in data.get("hits", []):
        title = (hit.get("title") or "").strip()
        link = (hit.get("url") or f"https://news.ycombinator.com/item?id={hit.get('objectID', '')}").strip()
        if not title:
            continue
        author = hit.get("author") or "Hacker News"
        points = hit.get("points") or 0
        digest = hashlib.md5(f"{title}|{link}".encode("utf-8")).hexdigest()[:8].upper()
        items.append(
            {
                "news_id": f"LIVE_{digest}",
                "category": "technology",
                "subcategory": "hacker news",
                "title": title,
                "abstract": f"Source: Hacker News (by {author}, {points} points).",
                "url": link,
                "train_clicks": 0,
                "source_label": "Hacker News",
            }
        )
    return items


def fetch_live_news(query: str, max_items: int = 12, timeout: int = 8) -> List[Dict[str, Any]]:
    """Search live English news & web articles across Google News, Bing News, Yahoo News, and Hacker News."""
    clean_query = query.strip()
    if not clean_query:
        return []

    encoded_q = quote_plus(clean_query)
    rss_urls = [
        f"https://news.google.com/rss/search?q={encoded_q}&hl=en-US&gl=US&ceid=US:en",
        f"https://www.bing.com/news/search?q={encoded_q}&setlang=en&format=rss",
        f"https://news.search.yahoo.com/rss?p={encoded_q}",
    ]
    headers = {"User-Agent": "Mozilla/5.0 (compatible; SemanticNewsRec/1.0)"}

    merged: List[Dict[str, Any]] = []
    seen_titles: set[str] = set()
    last_exc: Exception | None = None
    per_source_limit = max(4, (max_items + 1) // 2)

    for rss_url in rss_urls:
        try:
            resp = requests.get(rss_url, timeout=timeout, headers=headers)
            resp.raise_for_status()
            items = parse_news_rss(resp.text, max_items=per_source_limit)
            for it in items:
                key = it["title"].lower()
                if key not in seen_titles:
                    seen_titles.add(key)
                    merged.append(it)
                    if len(merged) >= max_items:
                        return merged
        except Exception as exc:
            last_exc = exc

    if len(merged) < max_items:
        try:
            hn_items = _fetch_hn_stories(clean_query, max_items=max_items - len(merged), timeout=timeout)
            for it in hn_items:
                key = it["title"].lower()
                if key not in seen_titles:
                    seen_titles.add(key)
                    merged.append(it)
                    if len(merged) >= max_items:
                        break
        except Exception as exc:
            last_exc = exc

    if merged:
        return merged[:max_items]
    if last_exc is not None:
        raise last_exc
    return []


def find_matching_web_articles(
    title: str,
    max_items: int = 3,
    timeout: int = 4,
) -> List[Dict[str, Any]]:
    """Safely search for real web articles matching the given title or topic."""
    clean_title = _WS_RE.sub(" ", (title or "").strip())
    if not clean_title:
        return []

    # Shorten long queries to improve RSS match rate
    words = clean_title.split()
    short_query = " ".join(words[:10]) if len(words) > 10 else clean_title
    try:
        items = fetch_live_news(short_query, max_items=max_items, timeout=timeout)
        if items:
            return items
    except Exception:
        pass

    if len(words) > 5:
        try:
            return fetch_live_news(" ".join(words[:5]), max_items=max_items, timeout=timeout)
        except Exception:
            return []
    return []
