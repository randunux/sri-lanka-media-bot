from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse, urlunparse

import requests
import feedparser
from bs4 import BeautifulSoup

from config import settings

_STOP_WORDS = {
    "the", "a", "an", "in", "on", "at", "to", "for", "of", "and", "or", "is",
    "are", "was", "were", "be", "by", "with", "from", "as", "that", "this",
    "it", "has", "have", "had", "will", "over", "after", "amid", "says", "said",
    "new", "sri", "lanka", "lankan",
    # Generic alert/template words so distinct districts/rivers aren't treated as duplicates
    "warning", "warnings", "alert", "alerts", "issued", "issue", "minor", "major",
    "flood", "floods", "rain", "rains", "heavy", "showers", "weather", "landslide",
    "areas", "area", "low", "lying", "district", "districts", "road", "closed",
    "update", "breaking", "police", "ministry", "department",
    "parliament", "parliamentary", "speaker", "minister", "ministers",
    "mp", "mps", "opposition", "leader", "government", "govt",
    "budget", "debate", "house", "statement", "remarks", "tells",
    "පාර්ලිමේන්තුව", "පාර්ලිමේන්තුවේදී", "ඇමති", "මන්ත්‍රී",
}

_MAX_SEEN_HISTORY = 1500
_MAX_PENDING_DRAFTS = 60


@dataclass
class ScrapedArticle:
    title: str
    summary: str
    url: str
    source_name: str
    feed_category: str
    published: str = ""


# =====================================================================
# ATOMIC JSON STATE HELPERS
# =====================================================================
def atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp:
            json.dump(data, tmp, ensure_ascii=False, indent=2)
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.remove(tmp_name)
        raise


def load_json_file(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


# =====================================================================
# URL NORMALIZATION & HEADLINE SIMILARITY DEDUPLICATION
# =====================================================================
def normalize_url(url: str) -> str:
    if not url:
        return ""
    parsed = urlparse(url.strip())
    clean_path = parsed.path.rstrip("/")
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), clean_path, "", "", ""))


def _headline_tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9\u0D80-\u0DFF]+", text.lower())
    return {w for w in words if len(w) > 2 and w not in _STOP_WORDS}


def headline_similarity(title_a: str, title_b: str) -> float:
    if not title_a or not title_b:
        return 0.0

    clean_a = re.sub(r"[^a-z0-9\u0D80-\u0DFF]+", " ", title_a.lower()).strip()
    clean_b = re.sub(r"[^a-z0-9\u0D80-\u0DFF]+", " ", title_b.lower()).strip()
    if clean_a == clean_b:
        return 1.0

    tokens_a = _headline_tokens(title_a)
    tokens_b = _headline_tokens(title_b)
    if not tokens_a or not tokens_b:
        return 0.0

    # If both headlines have numbers and share none, treat them as distinct updates unless token overlap is very high.
    nums_a = set(re.findall(r"\d+", title_a))
    nums_b = set(re.findall(r"\d+", title_b))
    number_penalty = 0.85 if (nums_a and nums_b and not (nums_a & nums_b)) else 1.0

    intersection = len(tokens_a & tokens_b)
    union = len(tokens_a | tokens_b)
    min_len = min(len(tokens_a), len(tokens_b))

    jaccard = intersection / float(union)
    overlap = intersection / float(min_len) if min_len >= 3 else 0.0

    return max(jaccard, overlap * 0.80) * number_penalty


def _clean_html(raw_html: str) -> str:
    if not raw_html:
        return ""
    text = BeautifulSoup(raw_html, "html.parser").get_text(separator=" ", strip=True)
    return re.sub(r"\s+", " ", text).strip()


# =====================================================================
# SEEN ARTICLES STATE (MARKED ONLY AFTER CONFIRMED DELIVERY)
# =====================================================================
def load_seen_articles() -> List[Dict[str, str]]:
    data = load_json_file(settings.SEEN_ARTICLES_FILE, {"articles": []})
    return data.get("articles", [])


def is_duplicate_article(url: str, title: str, seen_list: List[Dict[str, str]]) -> bool:
    norm_url = normalize_url(url)
    url_hash = hashlib.sha256(norm_url.encode("utf-8")).hexdigest()[:16] if norm_url else ""

    for item in seen_list:
        if url_hash and item.get("url_hash") == url_hash:
            return True
        prev_title = item.get("title", "")
        if prev_title and headline_similarity(title, prev_title) >= settings.SIMILARITY_THRESHOLD:
            return True
    return False


def mark_article_seen(
    url: str,
    title: str,
    source_name: str = "",
    card_headline: str = "",
) -> None:
    seen = load_seen_articles()
    norm_url = normalize_url(url)
    url_hash = hashlib.sha256(norm_url.encode("utf-8")).hexdigest()[:16] if norm_url else ""

    entry = {
        "url_hash": url_hash,
        "url": norm_url,
        "title": title.strip(),
        "source_name": source_name.strip(),
        "seen_at": settings.now_sl().isoformat(),
    }
    if card_headline:
        entry["card_headline"] = card_headline.replace("**", "").strip()

    seen.append(entry)
    if len(seen) > _MAX_SEEN_HISTORY:
        seen = seen[-_MAX_SEEN_HISTORY:]

    atomic_write_json(settings.SEEN_ARTICLES_FILE, {"articles": seen})


# =====================================================================
# PENDING DRAFTS STORE (SHORT ID FOR 64-BYTE TELEGRAM CALLBACK LIMIT)
# =====================================================================
def save_pending_draft(record: Dict[str, Any]) -> str:
    """
    Save draft metadata + top 3 candidate photo URLs under a compact 8-char ID.
    Used by 'Write ඇත්ත කතා' button handler (Phase 8) & Mini App editor (Phase 9).
    """
    store: Dict[str, Any] = load_json_file(settings.PENDING_DRAFTS_FILE, {"drafts": {}})
    drafts: Dict[str, Any] = store.get("drafts", {})

    draft_id = uuid.uuid4().hex[:8]
    record_copy = dict(record)
    record_copy["draft_id"] = draft_id
    record_copy["created_at"] = settings.now_sl().isoformat()
    drafts[draft_id] = record_copy

    # Prune oldest drafts if over cap
    if len(drafts) > _MAX_PENDING_DRAFTS:
        keys = list(drafts.keys())[-_MAX_PENDING_DRAFTS:]
        drafts = {k: drafts[k] for k in keys}

    atomic_write_json(settings.PENDING_DRAFTS_FILE, {"drafts": drafts})
    return draft_id


def get_pending_draft(draft_id: str) -> Optional[Dict[str, Any]]:
    store = load_json_file(settings.PENDING_DRAFTS_FILE, {"drafts": {}})
    return store.get("drafts", {}).get(draft_id)


def update_pending_draft(draft_id: str, updates: Dict[str, Any]) -> None:
    """Merge new fields (e.g. photo_message_id, telegram_file_id) into an existing draft."""
    store: Dict[str, Any] = load_json_file(settings.PENDING_DRAFTS_FILE, {"drafts": {}})
    drafts: Dict[str, Any] = store.get("drafts", {})
    if draft_id not in drafts:
        return
    drafts[draft_id].update(updates)
    atomic_write_json(settings.PENDING_DRAFTS_FILE, {"drafts": drafts})


def load_recent_published(limit: int = 40) -> List[str]:
    """Return the last `limit` published stories from seen_articles.json."""
    seen = load_seen_articles()
    recent: List[str] = []
    for item in seen[-limit:]:
        orig = (item.get("title") or "").strip()
        si = (item.get("card_headline") or "").replace("**", "").strip()
        if orig and si:
            recent.append(f"{orig}  ||  {si}")
        elif orig or si:
            recent.append(orig or si)
    return recent


# =====================================================================
# RSS FEED SCRAPER
# =====================================================================
_SKIP_TG_LINK_HOSTS = (
    "t.me",
    "telegram.me",
    "youtube.com",
    "youtu.be",
    "facebook.com",
    "fb.watch",
    "instagram.com",
    "whatsapp.com",
)


def _extract_article_link_from_tg(msg_div: Any, fallback_url: str) -> str:
    """Extract the external news article URL inside a Telegram post."""
    for a in msg_div.find_all("a", href=True):
        href = (a["href"] or "").strip()
        if not href.startswith(("http://", "https://")):
            continue
        host = urlparse(href).netloc.lower()
        if any(skip in host for skip in _SKIP_TG_LINK_HOSTS):
            continue
        return href
    return fallback_url


def _fetch_single_telegram_channel(channel: Dict[str, Any]) -> List[ScrapedArticle]:
    username = channel.get("username", "").strip().lstrip("@")
    name = channel.get("name", username).strip()
    category = channel.get("category", settings.DEFAULT_CATEGORY).strip()
    if not username:
        return []

    preview_url = f"https://t.me/s/{username}"
    articles: List[ScrapedArticle] = []
    try:
        resp = requests.get(
            preview_url,
            headers={"User-Agent": settings.USER_AGENT},
            timeout=settings.HTTP_TIMEOUT_SECONDS,
        )
        if resp.status_code != 200:
            return []

        soup = BeautifulSoup(resp.text, "html.parser")
        wraps = soup.select(".tgme_widget_message_wrap")
        # Newest posts are at the bottom of t.me/s/<channel>; reverse to check newest first
        for wrap in reversed(wraps[-12:]):
            text_div = wrap.select_one(".tgme_widget_message_text")
            if not text_div:
                continue

            date_link = wrap.select_one("a.tgme_widget_message_date")
            tg_permalink = (date_link.get("href") or "").strip() if date_link else preview_url
            article_url = _extract_article_link_from_tg(text_div, fallback_url=tg_permalink)

            raw_text = text_div.get_text(separator="\n", strip=True)
            # Strip raw URLs from the text so the title/summary stays clean
            clean_lines = [
                re.sub(r"https?://\S+", "", line).strip()
                for line in raw_text.splitlines()
            ]
            clean_lines = [line for line in clean_lines if len(line) >= 6]
            if not clean_lines:
                continue

            title = clean_lines[0][:180]
            summary = " ".join(clean_lines)
            time_el = wrap.select_one("time")
            published = (time_el.get("datetime") or "").strip() if time_el else ""

            articles.append(
                ScrapedArticle(
                    title=title,
                    summary=summary,
                    url=article_url,
                    source_name=name,
                    feed_category=category,
                    published=published,
                )
            )
    except Exception as exc:
        print(f"[scraper] Warning: failed to fetch Telegram @{username}: {exc}")
    return articles


_JUNK_TITLE_PATTERNS = (
    "horoscope",
    "zodiac",
    "obituary",
    "obituaries",
    "crossword",
    "sudoku",
    "lottery results",
    "mahajana sampatha",
    "govisetha",
    "ada kotipathi",
    "shanida wasana",
    "e-paper",
    "epaper",
    "ලග්න පලාපල",
    "දිනුම් ඇදීම",
)


def _looks_like_junk_title(title: str) -> bool:
    lower = title.lower()
    return any(pat in lower for pat in _JUNK_TITLE_PATTERNS)


def _fetch_single_feed(feed: Dict[str, Any]) -> Tuple[Dict[str, Any], List[Any]]:
    feed_url = feed.get("url", "").strip()
    feed_name = feed.get("name", "Unknown").strip()
    if not feed_url:
        return feed, []
    try:
        resp = requests.get(
            feed_url,
            headers={"User-Agent": settings.USER_AGENT},
            timeout=settings.HTTP_TIMEOUT_SECONDS,
        )
        if resp.status_code != 200:
            return feed, []
        parsed = feedparser.parse(resp.content)
        return feed, list(parsed.entries[: settings.PER_FEED_FETCH_DEPTH])
    except Exception as exc:
        print(f"[scraper] Warning: failed to fetch {feed_name}: {exc}")
        return feed, []


def fetch_fresh_articles(max_items: int = settings.MAX_CANDIDATES_TO_SCORE) -> List[ScrapedArticle]:
    feeds_cfg = settings.load_feeds_config()
    all_feeds = feeds_cfg.get("rss_feeds", []) + feeds_cfg.get("viral_radar_feeds", [])
    enabled_feeds = [f for f in all_feeds if f.get("enabled")]
    enabled_tg = [channel for channel in feeds_cfg.get("telegram_channels", []) if channel.get("enabled")]

    seen_history = load_seen_articles()
    batch_items: List[ScrapedArticle] = []
    batch_seen_proxy: List[Dict[str, str]] = list(seen_history)

    # Fetch all RSS feeds and Telegram channels concurrently
    total_sources = len(enabled_feeds) + len(enabled_tg)
    with ThreadPoolExecutor(max_workers=min(16, max(1, total_sources))) as pool:
        rss_futures = [pool.submit(_fetch_single_feed, feed) for feed in enabled_feeds]
        tg_futures = [pool.submit(_fetch_single_telegram_channel, channel) for channel in enabled_tg]
        feed_results = [future.result() for future in rss_futures]
        tg_results = [future.result() for future in tg_futures]

    # Build one cleaned mini-queue per source
    source_queues: List[List[ScrapedArticle]] = []

    for feed, entries in feed_results:
        feed_url = feed.get("url", "").strip()
        feed_name = feed.get("name", "Unknown").strip()
        feed_cat = feed.get("category", settings.DEFAULT_CATEGORY).strip()
        queue: List[ScrapedArticle] = []

        for entry in entries:
            title = _clean_html(entry.get("title", ""))
            link = (entry.get("link") or "").strip()
            summary = _clean_html(entry.get("summary") or entry.get("description") or "")
            published = (entry.get("published") or entry.get("updated") or "").strip()

            if not title or not link or _looks_like_junk_title(title):
                continue

            # Clean Google News "Title - Publisher" suffix to extract real publisher name
            source_name = feed_name
            if "news.google.com" in feed_url and " - " in title:
                title_part, pub_part = title.rsplit(" - ", 1)
                if len(pub_part) <= 45:
                    title = title_part.strip()
                    source_name = pub_part.strip()

            if is_duplicate_article(link, title, seen_history):
                continue

            queue.append(
                ScrapedArticle(
                    title=title,
                    summary=summary or title,
                    url=link,
                    source_name=source_name,
                    feed_category=feed_cat,
                    published=published,
                )
            )
        if queue:
            source_queues.append(queue)

    for tg_articles in tg_results:
        tg_queue = [
            art
            for art in tg_articles
            if art.title
            and not _looks_like_junk_title(art.title)
            and not is_duplicate_article(art.url, art.title, seen_history)
        ]
        if tg_queue:
            source_queues.append(tg_queue)

    # Round-Robin interleaving: take #1 from every source first, then #2, etc.
    round_idx = 0
    while len(batch_items) < max_items:
        added_this_round = False
        for queue in source_queues:
            if round_idx >= len(queue):
                continue
            added_this_round = True
            art = queue[round_idx]
            if is_duplicate_article(art.url, art.title, batch_seen_proxy):
                continue
            batch_items.append(art)
            batch_seen_proxy.append(
                {
                    "url_hash": hashlib.sha256(normalize_url(art.url).encode("utf-8")).hexdigest()[:16],
                    "title": art.title,
                }
            )
            if len(batch_items) >= max_items:
                return batch_items
        if not added_this_round:
            break
        round_idx += 1

    return batch_items


# =====================================================================
# FULL ARTICLE BODY EXTRACTOR (GIVES GEMINI REAL DETAILS, CITIES, FACTS)
# =====================================================================
def fetch_article_body(url: str, fallback_summary: str = "", max_chars: int = 3800) -> str:
    """Fetch the full article paragraphs so Gemini can write a detailed news report."""
    if not url:
        return fallback_summary
    try:
        resp = requests.get(
            url,
            headers={"User-Agent": settings.USER_AGENT},
            timeout=8,
            allow_redirects=True,
        )
        if resp.status_code != 200 or "news.google.com" in urlparse(resp.url).netloc:
            return fallback_summary

        soup = BeautifulSoup(resp.text, "html.parser")
        for tag in soup(["script", "style", "noscript", "header", "footer", "nav", "aside"]):
            tag.decompose()

        container = soup.find("article") or soup.find("main") or soup.body
        if not container:
            return fallback_summary

        paragraphs: List[str] = []
        for p in container.find_all("p"):
            txt = re.sub(r"\s+", " ", p.get_text(" ", strip=True)).strip()
            if len(txt) >= 45 and not txt.lower().startswith(("copyright", "all rights reserved", "subscribe")):
                paragraphs.append(txt)

        full_text = "\n\n".join(paragraphs).strip()
        if len(full_text) > len(fallback_summary):
            return full_text[:max_chars]
    except Exception:
        pass
    return fallback_summary