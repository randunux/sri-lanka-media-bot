from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageFilter

from config import settings

# URL fragments that usually indicate site logos, placeholders, or tracking pixels
_BAD_IMAGE_PATTERNS = (
    "logo",
    "favicon",
    "placeholder",
    "default-image",
    "default_img",
    "no-image",
    "avatar",
    "icon",
    "lh3.googleusercontent.com",
    "news.google.com",
    "gstatic.com",
    "hirunews",
)

_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}

_WIKIMEDIA_USER_AGENT = "SriLankaMediaBot/1.0 (https://github.com/sri-lanka-media-bot)"


def _http_session(wikimedia: bool = False) -> requests.Session:
    s = requests.Session()
    if wikimedia:
        s.headers.update({"User-Agent": _WIKIMEDIA_USER_AGENT})
    else:
        s.headers.update(
            {
                "User-Agent": settings.USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            }
        )
    return s


def _looks_like_bad_url(url: str) -> bool:
    lower = url.lower()
    if lower.endswith((".svg", ".gif", ".ico")):
        return True
    return any(bad in lower for bad in _BAD_IMAGE_PATTERNS)


def resolve_article_url(url: str) -> str:
    """Follow redirects (including Google News RSS links) to reach the real publisher URL."""
    if not url:
        return ""
    try:
        session = _http_session()
        resp = session.get(url, timeout=settings.HTTP_TIMEOUT_SECONDS, allow_redirects=True)
        final_url = resp.url or url
        # Some Google News wrappers include a canonical/meta refresh link in HTML
        if "news.google.com" in urlparse(final_url).netloc:
            soup = BeautifulSoup(resp.text, "html.parser")
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if href.startswith("http") and "google.com" not in href:
                    return href
        return final_url
    except Exception:
        return url


def _load_image_from_source(source: Optional[str]) -> Optional[Image.Image]:
    """Load a PIL Image from either a local path or an HTTP(S) URL."""
    if not source:
        return None

    p = Path(source)
    if p.exists() and p.is_file():
        try:
            img = Image.open(p)
            img.load()
            return img
        except Exception:
            return None

    parsed = urlparse(source)
    if parsed.scheme not in ("http", "https"):
        return None

    try:
        is_wiki = "wikimedia.org" in parsed.netloc or "wikipedia.org" in parsed.netloc
        session = _http_session(wikimedia=is_wiki)
        resp = session.get(source, timeout=settings.HTTP_TIMEOUT_SECONDS)
        if resp.status_code != 200:
            return None
        content_type = resp.headers.get("Content-Type", "").lower()
        if "image" not in content_type and not source.lower().endswith(tuple(_IMAGE_EXTS)):
            return None
        img = Image.open(io.BytesIO(resp.content))
        img.load()
        return img
    except Exception:
        return None


def validate_photo(
    source: str,
    min_width: Optional[int] = None,
    min_height: Optional[int] = None,
) -> Tuple[bool, Tuple[int, int]]:
    """
    Verify that an image loads cleanly, meets minimum pixel dimensions,
    and is not a tiny icon or ultra-wide banner.
    """
    cfg = settings.load_layout_config()["photo"]
    min_w = min_width or cfg["min_width"]
    min_h = min_height or cfg["min_height"]

    if source.startswith(("http://", "https://")) and _looks_like_bad_url(source):
        return False, (0, 0)

    img = _load_image_from_source(source)
    if img is None:
        return False, (0, 0)

    w, h = img.size
    if w < min_w or h < min_h:
        return False, (w, h)

    aspect = w / float(h)
    if aspect > 3.2 or aspect < 0.35:
        return False, (w, h)

    return True, (w, h)


# =====================================================================
# LAYER 1: Real Article og:image / twitter:image
# =====================================================================
_SKIP_OG_IMAGE_DOMAINS = (
    "news.google.com",
    "t.me",
    "telegram.me",
    "hirunews.lk",
)


def fetch_og_images(article_url: str) -> List[str]:
    host = urlparse(article_url).netloc.lower() if article_url else ""
    if not article_url or any(d in host for d in _SKIP_OG_IMAGE_DOMAINS):
        return []

    resolved = resolve_article_url(article_url)
    resolved_host = urlparse(resolved).netloc.lower() if resolved else ""
    if not resolved or any(d in resolved_host for d in _SKIP_OG_IMAGE_DOMAINS):
        return []

    found: List[str] = []
    try:
        session = _http_session()
        resp = session.get(resolved, timeout=settings.HTTP_TIMEOUT_SECONDS)
        if resp.status_code != 200:
            return []

        soup = BeautifulSoup(resp.text, "html.parser")
        meta_keys = [
            ("property", "og:image"),
            ("property", "og:image:secure_url"),
            ("name", "twitter:image"),
            ("name", "twitter:image:src"),
        ]
        for attr, val in meta_keys:
            for tag in soup.find_all("meta", attrs={attr: val}):
                content = (tag.get("content") or "").strip()
                if content:
                    abs_url = urljoin(resolved, content)
                    if abs_url not in found and not _looks_like_bad_url(abs_url):
                        found.append(abs_url)
    except Exception:
        return []

    return found


# =====================================================================
# LAYER 2: Local High-Res Curated Library (assets/people & assets/topics)
# =====================================================================
def _tokenize(text: str) -> set[str]:
    return {t for t in re.split(r"[^a-z0-9]+", text.lower()) if len(t) >= 2}


def find_local_assets(person_query: str = "", topic_query: str = "") -> List[str]:
    matches: List[Tuple[int, str]] = []
    search_dirs = [
        (settings.ASSETS_DIR / "people", _tokenize(person_query), 2),
        (settings.ASSETS_DIR / "topics", _tokenize(topic_query), 1),
    ]

    for folder, tokens, weight in search_dirs:
        if not folder.exists() or not tokens:
            continue
        for file in folder.iterdir():
            if file.is_file() and file.suffix.lower() in _IMAGE_EXTS:
                file_tokens = _tokenize(file.stem)
                overlap = len(tokens & file_tokens)
                if overlap > 0:
                    matches.append((overlap * weight, str(file)))

    matches.sort(key=lambda item: item[0], reverse=True)
    return [path for _, path in matches]


# =====================================================================
# LAYER 3: Wikipedia Main Portrait + Wikimedia Commons (Free, No Key)
# =====================================================================
def fetch_wikimedia_images(query: str, limit: int = 2) -> List[str]:
    if not query or not query.strip():
        return []

    urls: List[str] = []
    session = _http_session(wikimedia=True)

    # 3A. Wikipedia main page portrait (best hit for public figures & cricketers)
    try:
        resp = session.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "format": "json",
                "generator": "search",
                "gsrsearch": query.strip(),
                "gsrlimit": "3",
                "prop": "pageimages",
                "piprop": "thumbnail|original",
                "pithumbsize": "1200",
            },
            timeout=settings.HTTP_TIMEOUT_SECONDS,
        )
        if resp.status_code == 200:
            pages = resp.json().get("query", {}).get("pages", {})
            for page in sorted(pages.values(), key=lambda x: x.get("index", 999)):
                img_url = (
                    page.get("thumbnail", {}).get("source")
                    or page.get("original", {}).get("source")
                )
                if img_url and img_url not in urls and not _looks_like_bad_url(img_url):
                    urls.append(img_url)
    except Exception:
        pass

    # 3B. Wikimedia Commons bitmap search for extra candidates
    if len(urls) < limit * 2:
        try:
            resp = session.get(
                "https://commons.wikimedia.org/w/api.php",
                params={
                    "action": "query",
                    "format": "json",
                    "generator": "search",
                    "gsrnamespace": "6",
                    "gsrsearch": f"{query.strip()} filetype:bitmap",
                    "gsrlimit": str(max(limit * 3, 6)),
                    "prop": "imageinfo",
                    "iiprop": "url|size|mime",
                    "iiurlwidth": "1200",
                },
                timeout=settings.HTTP_TIMEOUT_SECONDS,
            )
            if resp.status_code == 200:
                pages = resp.json().get("query", {}).get("pages", {})
                for page in pages.values():
                    infos = page.get("imageinfo", [])
                    if not infos:
                        continue
                    info = infos[0]
                    if info.get("mime", "") not in ("image/jpeg", "image/png", "image/webp"):
                        continue
                    img_url = info.get("thumburl") or info.get("url")
                    if img_url and img_url not in urls and not _looks_like_bad_url(img_url):
                        urls.append(img_url)
                    if len(urls) >= limit * 2:
                        break
        except Exception:
            pass

    return urls


# =====================================================================
# LAYER 4A: Pexels API (Free Tier: 200 req/hr, 20,000/mo, Portrait-First)
# =====================================================================
def fetch_pexels_images(query: str, limit: int = 2) -> List[str]:
    api_key = getattr(settings, "PEXELS_API_KEY", "")
    if not api_key or not query or not query.strip():
        return []

    urls: List[str] = []
    try:
        session = _http_session()
        resp = session.get(
            "https://api.pexels.com/v1/search",
            params={
                "query": query.strip(),
                "per_page": max(limit * 2, 4),
                "orientation": "portrait",
            },
            headers={"Authorization": api_key},
            timeout=settings.HTTP_TIMEOUT_SECONDS,
        )
        if resp.status_code != 200:
            return []
        for item in resp.json().get("photos", []):
            src = item.get("src", {})
            raw_url = src.get("large2x") or src.get("large") or src.get("original")
            if raw_url and raw_url not in urls:
                urls.append(raw_url)
            if len(urls) >= limit * 2:
                break
    except Exception:
        return []

    return urls


# =====================================================================
# LAYER 4A: Pixabay API (Free Tier: 100 req/min, Portrait-First)
# =====================================================================
def fetch_pixabay_images(query: str, limit: int = 2) -> List[str]:
    if not settings.PIXABAY_API_KEY or not query or not query.strip():
        return []

    urls: List[str] = []
    try:
        session = _http_session()
        resp = session.get(
            "https://pixabay.com/api/",
            params={
                "key": settings.PIXABAY_API_KEY,
                "q": query.strip()[:100],
                "image_type": "photo",
                "orientation": "vertical",
                "safesearch": "true",
                "per_page": max(limit * 2, 4),
            },
            timeout=settings.HTTP_TIMEOUT_SECONDS,
        )
        if resp.status_code != 200:
            return []
        for item in resp.json().get("hits", []):
            raw_url = item.get("largeImageURL") or item.get("webformatURL")
            if raw_url and raw_url not in urls:
                urls.append(raw_url)
            if len(urls) >= limit * 2:
                break
    except Exception:
        return []

    return urls


# =====================================================================
# LAYER 4: Unsplash API (Free Tier, Portrait Orientation)
# =====================================================================
def fetch_unsplash_images(query: str, limit: int = 2) -> List[str]:
    if not settings.UNSPLASH_ACCESS_KEY or not query or not query.strip():
        return []

    urls: List[str] = []
    try:
        session = _http_session()
        resp = session.get(
            "https://api.unsplash.com/search/photos",
            params={
                "query": query.strip(),
                "per_page": max(limit * 2, 4),
                "content_filter": "high",
            },
            headers={"Authorization": f"Client-ID {settings.UNSPLASH_ACCESS_KEY}"},
            timeout=settings.HTTP_TIMEOUT_SECONDS,
        )
        if resp.status_code != 200:
            return []
        for item in resp.json().get("results", []):
            raw_url = item.get("urls", {}).get("regular") or item.get("urls", {}).get("full")
            if raw_url and raw_url not in urls:
                urls.append(raw_url)
            if len(urls) >= limit * 2:
                break
    except Exception:
        return []

    return urls


# =====================================================================
# MAIN 4-LAYER WATERFALL ORCHESTRATOR
# =====================================================================
def collect_photo_candidates(
    article_url: str = "",
    person_query: str = "",
    topic_query: str = "",
    unsplash_query: str = "",
    max_candidates: int = 3,
) -> Dict[str, object]:
    """
    Run the 4-layer photo waterfall and return up to `max_candidates`
    verified, high-resolution photo sources.
    """
    verified: List[Dict[str, object]] = []
    seen: set[str] = set()

    def _try_add(source: str, layer: str) -> None:
        if len(verified) >= max_candidates or source in seen:
            return
        seen.add(source)
        ok, (w, h) = validate_photo(source)
        if ok:
            verified.append({"source": source, "layer": layer, "width": w, "height": h})

    # Layer 1: Article og:image
    if article_url:
        for url in fetch_og_images(article_url):
            _try_add(url, "og_image")

    # Layer 2: Local curated library
    for path in find_local_assets(person_query=person_query, topic_query=topic_query):
        _try_add(path, "local_library")

    # Layer 3: Wikimedia Commons (real people / cricketers / landmarks)
    wiki_q = person_query or topic_query
    if wiki_q and len(verified) < max_candidates:
        for url in fetch_wikimedia_images(wiki_q, limit=max_candidates):
            _try_add(url, "wikimedia")

    # Layer 4: Pexels / Pixabay Portrait Fallback (Unsplash kept only as backup)
    stock_q = unsplash_query or topic_query or "Sri Lanka Colombo"
    if len(verified) < max_candidates:
        for url in fetch_pexels_images(stock_q, limit=max_candidates):
            _try_add(url, "pexels")
    if len(verified) < max_candidates:
        for url in fetch_pixabay_images(stock_q, limit=max_candidates):
            _try_add(url, "pixabay")
    if len(verified) < max_candidates:
        for url in fetch_unsplash_images(stock_q, limit=max_candidates):
            _try_add(url, "unsplash")

    candidate_sources = [item["source"] for item in verified]
    return {
        "primary": candidate_sources[0] if candidate_sources else None,
        "candidates": candidate_sources,
        "details": verified,
    }


# =====================================================================
# FACE-SAFE SMART CROP & SUBTLE SHARPENING (1080x1350 Clean Impact Photo)
# =====================================================================
def prepare_impact_photo(
    photo_source: str,
    output_path: Path,
    width: int = 1080,
    height: int = 1350,
    focus_x: float = 0.50,
    focus_y: float = 0.20,
    sharpen: bool = True,
) -> Path:
    """
    Crop any photo to exact 1080x1350 using upper-center face-safe framing (focus_y=0.20),
    apply subtle sharpening, and save a crisp image with NO text or overlays.
    Used for 'Aththa Katha' clean photos and optional card pre-processing.
    """
    img = _load_image_from_source(photo_source)
    if img is None:
        raise ValueError(f"Could not load photo from: {photo_source}")

    img = img.convert("RGB")
    src_w, src_h = img.size
    target_ratio = width / float(height)
    src_ratio = src_w / float(src_h)

    if src_ratio > target_ratio:
        # Image is wider than 4:5 -> crop horizontally around focus_x
        new_w = int(round(src_h * target_ratio))
        max_left = max(src_w - new_w, 0)
        left = int(round(max_left * focus_x))
        box = (left, 0, left + new_w, src_h)
    else:
        # Image is taller than 4:5 -> crop vertically around focus_y (0.20 keeps faces safe)
        new_h = int(round(src_w / target_ratio))
        max_top = max(src_h - new_h, 0)
        top = int(round(max_top * focus_y))
        box = (0, top, src_w, top + new_h)

    cropped = img.crop(box).resize((width, height), Image.Resampling.LANCZOS)

    if sharpen:
        cropped = cropped.filter(ImageFilter.UnsharpMask(radius=1.2, percent=110, threshold=3))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.suffix.lower() == ".png":
        cropped.save(output_path, format="PNG", optimize=True)
    else:
        cropped.save(output_path, format="JPEG", quality=94, optimize=True)

    return output_path