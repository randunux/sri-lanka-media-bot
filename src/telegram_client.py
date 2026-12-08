from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

from config import settings

_API_BASE = "https://api.telegram.org/bot{token}/{method}"
_MAX_PHOTO_CAPTION = 1024


def _ensure_token() -> str:
    if not settings.TELEGRAM_BOT_TOKEN:
        raise ValueError("TELEGRAM_BOT_TOKEN is missing in .env or environment variables.")
    return settings.TELEGRAM_BOT_TOKEN


def _post_with_retry(
    method: str,
    data: Dict[str, Any],
    files: Optional[Dict[str, Any]] = None,
    max_retries: int = 3,
) -> Dict[str, Any]:
    """Call Telegram Bot API with automatic backoff on 429 rate limits and 5xx errors."""
    url = _API_BASE.format(token=_ensure_token(), method=method)

    for attempt in range(1, max_retries + 1):
        try:
            resp = requests.post(url, data=data, files=files, timeout=30)
            if resp.status_code == 200:
                payload = resp.json()
                if payload.get("ok"):
                    return payload
                raise RuntimeError(f"Telegram API returned ok=False: {payload}")

            if resp.status_code == 429:
                retry_after = 5
                try:
                    retry_after = int(resp.json().get("parameters", {}).get("retry_after", 5))
                except Exception:
                    pass
                time.sleep(min(retry_after + 1, 30))
                continue

            if resp.status_code >= 500 and attempt < max_retries:
                time.sleep(2 * attempt)
                continue

            raise RuntimeError(f"Telegram HTTP {resp.status_code}: {resp.text}")
        except requests.RequestException as exc:
            if attempt >= max_retries:
                raise RuntimeError(f"Telegram request failed after {max_retries} attempts: {exc}") from exc
            time.sleep(2 * attempt)

    raise RuntimeError(f"Telegram call '{method}' exhausted retries.")


def _build_voj_keyboard(
    draft_id: str,
    aththa_recommended: bool = False,
) -> Dict[str, Any]:
    """
    Build inline buttons respecting Telegram's 64-byte callback_data limit.
    """
    ak_label = (
        "🔥 Write ඇත්ත කතා (Recommended)"
        if aththa_recommended
        else "✍️ Write ඇත්ත කතා"
    )
    row1: List[Dict[str, str]] = [
        {"text": ak_label, "callback_data": f"ak:{draft_id}"}
    ]

    mini_url = settings.MINI_APP_URL
    if mini_url and mini_url.startswith("https://") and "yourusername" not in mini_url:
        sep = "&" if "?" in mini_url else "?"
        row1.append({"text": "🎨 Edit Card", "url": f"{mini_url}{sep}draft={draft_id}"})

    row2: List[Dict[str, str]] = [
        {"text": "⭐ Good", "callback_data": f"good:{draft_id}"},
        {"text": "👎 Skip Pattern", "callback_data": f"bad:{draft_id}"},
    ]

    return {"inline_keyboard": [row1, row2]}


def send_voj_draft(
    image_path: Path,
    caption: str,
    draft_id: str,
    aththa_recommended: bool = False,
    aththa_reason: str = "",
    chat_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Send a Voice of Justice 1080x1350 card + Sinhala caption + inline buttons to Telegram.
    Automatically splits into Photo + Text if the caption exceeds Telegram's 1024-char limit.
    """
    target_chat = chat_id or settings.VOJ_CHAT_ID
    if not target_chat:
        raise ValueError("VOJ_CHAT_ID is missing in .env or environment variables.")

    full_text = caption.strip()

    keyboard = _build_voj_keyboard(draft_id=draft_id, aththa_recommended=aththa_recommended)
    reply_markup_json = json.dumps(keyboard, ensure_ascii=False)

    if len(full_text) <= _MAX_PHOTO_CAPTION:
        with open(image_path, "rb") as img_file:
            return _post_with_retry(
                "sendPhoto",
                data={
                    "chat_id": target_chat,
                    "caption": full_text,
                    "reply_markup": reply_markup_json,
                },
                files={"photo": (image_path.name, img_file, "image/png")},
            )

    # Overflow-safe fallback: send card image first, then full post text + buttons
    with open(image_path, "rb") as img_file:
        _post_with_retry(
            "sendPhoto",
            data={
                "chat_id": target_chat,
                "caption": "📰 Voice of Justice // යුක්තියේ හඬ (Draft)",
            },
            files={"photo": (image_path.name, img_file, "image/png")},
        )

    return _post_with_retry(
        "sendMessage",
        data={
            "chat_id": target_chat,
            "text": full_text[:4096],
            "reply_markup": reply_markup_json,
            "disable_web_page_preview": "true",
        },
    )


def send_aththa_draft(
    image_path: Optional[Path],
    caption: str,
    chat_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Send a clean 1080x1350 impact photo + Aththa Katha commentary (or text-only fallback)."""
    target_chat = chat_id or settings.ATHTHA_CHAT_ID
    if not target_chat:
        raise ValueError("ATHTHA_CHAT_ID is missing in .env or environment variables.")

    full_text = caption.strip()

    if not image_path or not image_path.exists():
        return _post_with_retry(
            "sendMessage",
            data={
                "chat_id": target_chat,
                "text": full_text[:4096],
                "disable_web_page_preview": "true",
            },
        )

    mime = "image/png" if image_path.suffix.lower() == ".png" else "image/jpeg"

    if len(full_text) <= _MAX_PHOTO_CAPTION:
        with open(image_path, "rb") as img_file:
            return _post_with_retry(
                "sendPhoto",
                data={"chat_id": target_chat, "caption": full_text},
                files={"photo": (image_path.name, img_file, mime)},
            )

    with open(image_path, "rb") as img_file:
        _post_with_retry(
            "sendPhoto",
            data={"chat_id": target_chat, "caption": "🗣️ ඇත්ත කතා (Clean Impact Photo)"},
            files={"photo": (image_path.name, img_file, mime)},
        )

    return _post_with_retry(
        "sendMessage",
        data={
            "chat_id": target_chat,
            "text": full_text[:4096],
            "disable_web_page_preview": "true",
        },
    )