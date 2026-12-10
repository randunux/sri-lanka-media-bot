from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Literal, Optional

from google.genai import types
from pydantic import BaseModel, Field

from config import settings
from src.ai_writer import (
    _check_and_increment_api_usage,
    _generate_with_retry,
    _get_client,
    load_style_samples,
    sanitize_sinhala_english,
)
from src.photo_waterfall import collect_photo_candidates, prepare_impact_photo
from src.scraper import get_pending_draft, save_pending_draft, update_pending_draft
from src.telegram_client import send_aththa_draft


class AththaKathaDraft(BaseModel):
    public_impact_analysis: str = Field(
        description="Brief internal analysis (2-3 sentences) of how this event actually impacts ordinary Sri Lankans in real life."
    )
    tone_verdict: Literal["positive", "critical", "balanced"] = Field(
        description="positive if genuinely good news for citizens; critical if harmful/unfair/mismanaged; balanced if mixed."
    )
    facebook_post: str = Field(
        description="Sharp, natural spoken Sri Lankan Sinhala commentary post (4-6 punchy paragraphs) for 'Aththa Katha // ඇත්ත කතා'. Keep unnatural-in-Sinhala English terms/names in English. End with a natural engagement question for readers."
    )
    fallback_photo_query: str = Field(
        default="",
        description="2-3 word English visual query in case saved photos are unavailable.",
    )


def _build_aththa_system_prompt() -> str:
    samples = load_style_samples(settings.ATHTHA_STYLE_FILE)
    style_block = (
        f"\n\nUSER'S OWN 'ATHTHA KATHA' STYLE SAMPLES (mirror this spoken rhythm and voice):\n{samples}"
        if samples
        else ""
    )

    return f"""You are the voice behind "Aththa Katha // ඇත්ත කතා", a sharp, honest, grounded Sri Lankan public commentary Facebook page.

STRICT EDITORIAL RULES:
1. RESEARCH-FIRST IMPACT ANALYSIS:
   - Before writing, evaluate how this event genuinely affects ordinary Sri Lankans (cost of living, jobs, rights, public services, safety, future).
2. DYNAMIC, HONEST TONE (NO LAZY CLICHÉS):
   - If the news is genuinely GOOD for ordinary people -> write with an encouraging, positive, grounded vibe (give credit where it's genuinely due).
   - If the news is BAD, unfair, or hurts the public -> call it out directly, honestly, and fearlessly based on real facts and public impact.
   - NEVER use repetitive lazy clichés, partisan propaganda, or unverified personal defamation. Stick strictly to verified facts in the provided story.
3. NATURAL SPOKEN SRI LANKAN SINHALA:
   - Write in conversational, sharp spoken Sinhala—the way a smart, observant Sri Lankan actually talks, NOT stiff newsreader or Google-Translate Sinhala.
   - Keep English words that look or sound unnatural in Sinhala in pure English (e.g., IMF, Repo Rate, CBSL, Tax, Tariff, global names, brands).
4. STRUCTURE & ENGAGEMENT:
   - Open with a strong 1–2 line hook that stops people scrolling.
   - Unpack the real-life impact in 3–5 short, mobile-friendly paragraphs.
   - Close with a genuine, thought-provoking question that invites Sri Lankans to share their view in the comments.{style_block}"""


def generate_aththa_commentary(
    title: str,
    summary: str,
    source_name: str = "",
) -> AththaKathaDraft:
    """Generate a research-first Aththa Katha commentary post for a specific story."""
    client = _get_client()

    user_prompt = (
        f"News Source: {source_name or 'Unknown'}\n"
        f"Story Headline: {title}\n\n"
        f"Verified Story Details:\n{summary}\n"
    )

    response = _generate_with_retry(
        client=client,
        model=settings.ATHTHA_GEMINI_MODEL,
        contents=user_prompt,
        config=types.GenerateContentConfig(
            system_instruction=_build_aththa_system_prompt(),
            response_mime_type="application/json",
            response_schema=AththaKathaDraft,
            temperature=0.55,
        ),
    )
    _check_and_increment_api_usage()

    draft = (
        response.parsed
        if response.parsed is not None
        else AththaKathaDraft.model_validate_json(response.text)
    )
    draft.facebook_post = sanitize_sinhala_english(draft.facebook_post)
    return draft


def _select_clean_photo(draft_record: dict, fallback_query: str) -> Optional[Path]:
    """
    Build a crisp 1080x1350 clean impact photo (NO text, NO logo, NO badge).
    Tries saved candidates -> story waterfall -> broad Sri Lanka fallback.
    Returns None instead of crashing if all remote downloads fail.
    """
    candidates = list(draft_record.get("photo_candidates") or [])
    out_path = settings.PREVIEW_DIR / f"aththa_{draft_record.get('draft_id', 'draft')}.jpg"

    for source in candidates:
        try:
            return prepare_impact_photo(source, out_path)
        except Exception as exc:
            print(f"[aththa] Saved photo skipped ({exc})")

    # Pass 2: fresh 4-layer waterfall for this story
    res = collect_photo_candidates(
        person_query=draft_record.get("person_query", ""),
        topic_query=draft_record.get("topic_query", ""),
        unsplash_query=fallback_query or draft_record.get("unsplash_query", "") or "Sri Lanka Colombo",
        max_candidates=3,
    )
    for source in res.get("candidates", []):  # type: ignore[union-attr]
        try:
            return prepare_impact_photo(source, out_path)
        except Exception as exc:
            print(f"[aththa] Waterfall photo skipped ({exc})")

    # Pass 3: guaranteed broad Sri Lanka fallback (Wikimedia/Unsplash)
    broad = collect_photo_candidates(
        topic_query="Colombo",
        unsplash_query="Sri Lanka",
        max_candidates=2,
    )
    for source in broad.get("candidates", []):  # type: ignore[union-attr]
        try:
            return prepare_impact_photo(source, out_path)
        except Exception:
            continue

    print("[aththa] Warning: no impact photo could be downloaded; sending text-only draft.")
    return None


def run_aththa_for_draft(draft_id: str, dry_run: bool = False) -> None:
    record = get_pending_draft(draft_id)
    if not record:
        raise ValueError(f"Draft ID '{draft_id}' not found in data/pending_drafts.json.")

    print(f"[aththa] Generating ඇත්ත කතා for draft_id={draft_id}: {record.get('title')}")
    commentary = generate_aththa_commentary(
        title=record.get("title", ""),
        summary=record.get("summary") or record.get("facebook_post", ""),
        source_name=record.get("source_name", ""),
    )

    photo_path = _select_clean_photo(record, commentary.fallback_photo_query)
    caption = commentary.facebook_post.strip()

    if dry_run:
        print(f"[DRY-RUN Aththa] Tone: {commentary.tone_verdict}")
        print(f"[DRY-RUN Aththa] Impact: {commentary.public_impact_analysis}")
        print(f"[DRY-RUN Aththa] Clean Photo Saved: {photo_path}")
        print(f"\n--- ඇත්ත කතා POST ---\n{caption}\n")
        return

    aththa_draft_id = save_pending_draft(
        {
            "page": "aththa",
            "source_draft_id": draft_id,
            "title": record.get("title", ""),
            "source_name": record.get("source_name", ""),
            "category": record.get("category", "local_news"),
            "facebook_post": caption,
            "caption": caption,
            "photo_candidates": record.get("photo_candidates", []),
        }
    )
    tg_meta = send_aththa_draft(
        image_path=photo_path,
        caption=caption,
        draft_id=aththa_draft_id,
    )
    update_pending_draft(aththa_draft_id, tg_meta)
    print(f"[aththa] Sent ඇත්ත කතා draft to Telegram! (draft_id={aththa_draft_id})")


def main() -> None:
    parser = argparse.ArgumentParser(description="Human-triggered Aththa Katha generator")
    parser.add_argument("--draft-id", required=True, help="8-char draft ID from pending_drafts.json")
    parser.add_argument("--dry-run", action="store_true", help="Preview locally without sending to Telegram.")
    args = parser.parse_args()

    run_aththa_for_draft(draft_id=args.draft_id.strip(), dry_run=args.dry_run)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)