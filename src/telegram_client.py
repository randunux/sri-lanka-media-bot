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


def _extract_photo_meta(resp: Dict[str, Any]) -> Dict[str, Any]:
    msg = resp.get("result") or {}
    photos = msg.get("photo") or []
    file_id = photos[-1].get("file_id", "") if photos else ""
    return {
        "chat_id": str(msg.get("chat", {}).get("id", "")),
        "photo_message_id": msg.get("message_id"),
        "telegram_file_id": file_id,
    }


def _build_voj_keyboard(
    draft_id: str,
    aththa_recommended: bool = False,
) -> Dict[str, Any]:
    row1: List[Dict[str, str]] = [
        {"text": "🚀 Post to Facebook", "callback_data": f"fb:{draft_id}"}
    ]
    mini_url = settings.MINI_APP_URL
    if mini_url and mini_url.startswith("https://") and "yourusername" not in mini_url:
        sep = "&" if "?" in mini_url else "?"
        row1.append({"text": "🎨 Edit Card", "url": f"{mini_url}{sep}draft={draft_id}"})

    ak_label = (
        "🔥 Write ඇත්ත කතා (Recommended)"
        if aththa_recommended
        else "✍️ Write ඇත්ත කතා"
    )
    row2: List[Dict[str, str]] = [
        {"text": ak_label, "callback_data": f"ak:{draft_id}"}
    ]

    row3: List[Dict[str, str]] = [
        {"text": "⭐ Good", "callback_data": f"good:{draft_id}"},
        {"text": "👎 Skip Pattern", "callback_data": f"bad:{draft_id}"},
    ]

    return {"inline_keyboard": [row1, row2, row3]}


def _build_aththa_keyboard(draft_id: str) -> Dict[str, Any]:
    return {
        "inline_keyboard": [
            [{"text": "🚀 Post to Facebook", "callback_data": f"fb:{draft_id}"}]
        ]
    }


def send_voj_draft(
    image_path: Path,
    caption: str,
    draft_id: str,
    aththa_recommended: bool = False,
    aththa_reason: str = "",
    chat_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Send a Voice of Justice 1080x1350 card + caption + buttons and return Telegram media IDs."""
    target_chat = chat_id or settings.VOJ_CHAT_ID
    if not target_chat:
        raise ValueError("VOJ_CHAT_ID is missing in .env or environment variables.")

    full_text = caption.strip()
    keyboard = _build_voj_keyboard(draft_id=draft_id, aththa_recommended=aththa_recommended)
    reply_markup_json = json.dumps(keyboard, ensure_ascii=False)

    if len(full_text) <= _MAX_PHOTO_CAPTION:
        with open(image_path, "rb") as img_file:
            resp = _post_with_retry(
                "sendPhoto",
                data={
                    "chat_id": target_chat,
                    "caption": full_text,
                    "reply_markup": reply_markup_json,
                },
                files={"photo": (image_path.name, img_file, "image/png")},
            )
        meta = _extract_photo_meta(resp)
        meta["text_message_id"] = None
        return meta

    # Overflow-safe fallback: send card image first, then full post text + buttons
    with open(image_path, "rb") as img_file:
        photo_resp = _post_with_retry(
            "sendPhoto",
            data={
                "chat_id": target_chat,
                "caption": "📰 Voice of Justice // යුක්තියේ හඬ (Draft)",
            },
            files={"photo": (image_path.name, img_file, "image/png")},
        )

    text_resp = _post_with_retry(
        "sendMessage",
        data={
            "chat_id": target_chat,
            "text": full_text[:4096],
            "reply_markup": reply_markup_json,
            "disable_web_page_preview": "true",
        },
    )
    meta = _extract_photo_meta(photo_resp)
    meta["text_message_id"] = (text_resp.get("result") or {}).get("message_id")
    return meta


def send_aththa_draft(
    image_path: Optional[Path],
    caption: str,
    draft_id: Optional[str] = None,
    chat_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Send a clean 1080x1350 impact photo + Aththa Katha commentary + FB button."""
    target_chat = chat_id or settings.ATHTHA_CHAT_ID
    if not target_chat:
        raise ValueError("ATHTHA_CHAT_ID is missing in .env or environment variables.")

    full_text = caption.strip()
    reply_markup_json = (
        json.dumps(_build_aththa_keyboard(draft_id), ensure_ascii=False)
        if draft_id
        else None
    )

    if not image_path or not image_path.exists():
        data: Dict[str, Any] = {
            "chat_id": target_chat,
            "text": full_text[:4096],
            "disable_web_page_preview": "true",
        }
        if reply_markup_json:
            data["reply_markup"] = reply_markup_json
        resp = _post_with_retry("sendMessage", data=data)
        return {
            "chat_id": str(target_chat),
            "photo_message_id": None,
            "telegram_file_id": "",
            "text_message_id": (resp.get("result") or {}).get("message_id"),
        }

    mime = "image/png" if image_path.suffix.lower() == ".png" else "image/jpeg"

    if len(full_text) <= _MAX_PHOTO_CAPTION:
        data = {"chat_id": target_chat, "caption": full_text}
        if reply_markup_json:
            data["reply_markup"] = reply_markup_json
        with open(image_path, "rb") as img_file:
            resp = _post_with_retry(
                "sendPhoto",
                data=data,
                files={"photo": (image_path.name, img_file, mime)},
            )
        meta = _extract_photo_meta(resp)
        meta["text_message_id"] = None
        return meta

    with open(image_path, "rb") as img_file:
        photo_resp = _post_with_retry(
            "sendPhoto",
            data={"chat_id": target_chat, "caption": "🗣️ ඇත්ත කතා (Clean Impact Photo)"},
            files={"photo": (image_path.name, img_file, mime)},
        )

    text_data: Dict[str, Any] = {
        "chat_id": target_chat,
        "text": full_text[:4096],
        "disable_web_page_preview": "true",
    }
    if reply_markup_json:
        text_data["reply_markup"] = reply_markup_json
    text_resp = _post_with_retry("sendMessage", data=text_data)

    meta = _extract_photo_meta(photo_resp)
    meta["text_message_id"] = (text_resp.get("result") or {}).get("message_id")
    return meta