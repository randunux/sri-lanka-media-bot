from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

# --- Base Paths ---
BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = BASE_DIR / "config"
ASSETS_DIR = BASE_DIR / "assets"
DATA_DIR = BASE_DIR / "data"
OUTPUT_DIR = BASE_DIR / "output"
PREVIEW_DIR = OUTPUT_DIR / "preview"
MANUAL_INPUT_DIR = BASE_DIR / "manual_input"

# Load local .env if present (GitHub Actions injects env vars directly)
load_dotenv(BASE_DIR / ".env")

# --- Timezone & Quiet Hours (Asia/Colombo, UTC+5:30) ---
TIMEZONE_NAME = "Asia/Colombo"
TZ = ZoneInfo(TIMEZONE_NAME)
QUIET_HOURS_ENABLED = True
QUIET_START_HOUR = 23  # 11:00 PM SL time
QUIET_END_HOUR = 6     # 06:00 AM SL time (non-breaking drafts skipped in this window)

# --- AI Model Routing (Swap to paid model in 1 line anytime) ---
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
# Swap to "gemini-4-hydrogen" when you upgrade to a paid Gemini tier
VOJ_GEMINI_MODEL = os.getenv("VOJ_GEMINI_MODEL", "gemini-3.6-flash")
ATHTHA_GEMINI_MODEL = os.getenv("ATHTHA_GEMINI_MODEL", "gemini-3.6-flash")
BATCH_FILTER_GEMINI_MODEL = os.getenv("BATCH_FILTER_GEMINI_MODEL", "gemini-3.5-flash-lite")
GEMINI_FALLBACK_MODELS = ["gemini-3.8-flash", "gemini-3.5-flash-lite"]

# --- Rate Limits & Safety Caps ---
MAX_ARTICLES_PER_RUN = 10         # Normal per-run cap
BREAKING_FAST_PASS_EXTRA = 3      # Extra urgent slots for is_breaking=True stories
MAX_CANDIDATES_TO_SCORE = 30      # Round-Robin pool sent to 1-call Batch Filter
PER_FEED_FETCH_DEPTH = 14         # Entries scanned per RSS feed
DAILY_API_CALL_CAP = 150          # Safe headroom for 15-min daytime schedule + Aththa taps
SIMILARITY_THRESHOLD = 0.58       # Blocks true duplicates without blocking separate districts/rivers

# --- Image Waterfall & APIs ---
UNSPLASH_ACCESS_KEY = os.getenv("UNSPLASH_ACCESS_KEY", "").strip()
PIXABAY_API_KEY = os.getenv("PIXABAY_API_KEY", "").strip()
HTTP_TIMEOUT_SECONDS = 7
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# --- Telegram & Hosting URLs ---
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
VOJ_CHAT_ID = os.getenv("VOJ_CHAT_ID", "").strip()
ATHTHA_CHAT_ID = os.getenv("ATHTHA_CHAT_ID", "").strip()
TELEGRAM_WEBHOOK_SECRET = os.getenv("TELEGRAM_WEBHOOK_SECRET", "").strip()
MINI_APP_URL = os.getenv("MINI_APP_URL", "").strip()
CORS_PROXY_URL = os.getenv("CORS_PROXY_URL", "").strip()

# --- Future Facebook Graph API ---
FB_VOJ_PAGE_ID = os.getenv("FB_VOJ_PAGE_ID", "").strip()
FB_VOJ_PAGE_ACCESS_TOKEN = os.getenv("FB_VOJ_PAGE_ACCESS_TOKEN", "").strip()
FB_ATHTHA_PAGE_ID = os.getenv("FB_ATHTHA_PAGE_ID", "").strip()
FB_ATHTHA_PAGE_ACCESS_TOKEN = os.getenv("FB_ATHTHA_PAGE_ACCESS_TOKEN", "").strip()

# --- State Files ---
SEEN_ARTICLES_FILE = DATA_DIR / "seen_articles.json"
PENDING_DRAFTS_FILE = DATA_DIR / "pending_drafts.json"
VOJ_STYLE_FILE = ASSETS_DIR / "style_samples" / "voice_of_justice_samples.txt"
ATHTHA_STYLE_FILE = ASSETS_DIR / "style_samples" / "aththa_katha_samples.txt"
CORRECTIONS_FILE = ASSETS_DIR / "style_samples" / "corrections.txt"
FEEDBACK_FILE = DATA_DIR / "feedback.json"

# --- Category Tags & Default Color Preset Mapping ---
VALID_CATEGORIES = {
    "breaking": "assets/tags/breaking.png",
    "local_news": "assets/tags/local_news.png",
    "world_news": "assets/tags/world_news.png",
    "business": "assets/tags/business.png",
    "politics": "assets/tags/politics.png",
    "cricket": "assets/tags/cricket.png",
    "tech": "assets/tags/tech.png",
    "law": "assets/tags/law.png",
    "science": "assets/tags/science.png",
    "weather": "assets/tags/weather.png",
}
DEFAULT_CATEGORY = "local_news"

CATEGORY_DEFAULT_PRESET = {
    "breaking": "default",
    "local_news": "default",
    "world_news": "default",
    "business": "default",
    "politics": "default",
    "cricket": "default",
    "tech": "default",
    "law": "default",
    "science": "default",
    "weather": "default",
}


def load_layout_config() -> dict:
    with open(CONFIG_DIR / "layout_config.json", "r", encoding="utf-8") as f:
        return json.load(f)


def load_feeds_config() -> dict:
    with open(CONFIG_DIR / "feeds.json", "r", encoding="utf-8") as f:
        return json.load(f)


def get_tag_path(category: str) -> Path:
    rel = VALID_CATEGORIES.get(category, VALID_CATEGORIES[DEFAULT_CATEGORY])
    path = BASE_DIR / rel
    if not path.exists():
        return BASE_DIR / VALID_CATEGORIES[DEFAULT_CATEGORY]
    return path


def now_sl() -> datetime:
    return datetime.now(TZ)


def is_quiet_hours() -> bool:
    if not QUIET_HOURS_ENABLED:
        return False
    hour = now_sl().hour
    if QUIET_START_HOUR > QUIET_END_HOUR:
        return hour >= QUIET_START_HOUR or hour < QUIET_END_HOUR
    return QUIET_START_HOUR <= hour < QUIET_END_HOUR