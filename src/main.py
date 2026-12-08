from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional

from playwright.sync_api import sync_playwright

from config import settings
from src.ai_writer import (
    evaluate_and_draft_voj,
    extract_manual_submission_meta,
    format_voj_caption,
)
from src.card_renderer import render_news_card
from src.photo_waterfall import collect_photo_candidates, prepare_impact_photo
from src.scraper import (
    fetch_article_body,
    fetch_fresh_articles,
    load_recent_published,
    mark_article_seen,
    save_pending_draft,
)
from src.telegram_client import send_aththa_draft, send_voj_draft


def run_automated_pipeline(
    dry_run: bool = False,
    limit: int = settings.MAX_ARTICLES_PER_RUN,
    ignore_quiet_hours: bool = False,
) -> None:
    quiet = settings.is_quiet_hours() and not ignore_quiet_hours
    print(
        f"[main] Starting Voice of Justice pipeline | SL Time: "
        f"{settings.now_sl().strftime('%Y-%m-%d %H:%M %Z')} | Dry-Run: {dry_run} | Quiet Hours: {quiet}"
    )

    articles = fetch_fresh_articles(max_items=settings.MAX_CANDIDATES_TO_SCORE)
    print(f"[main] Scraped {len(articles)} fresh candidate articles.")
    if not articles:
        print("[main] No new stories. Exiting early.")
        return

    recent_titles = load_recent_published(limit=40)
    delivered = 0
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            for idx, article in enumerate(articles, start=1):
                if delivered >= limit:
                    break

                print(f"\n[{idx}/{len(articles)}] Evaluating: {article.title} ({article.source_name})")
                full_body = fetch_article_body(article.url, fallback_summary=article.summary)
                try:
                    draft = evaluate_and_draft_voj(
                        title=article.title,
                        summary=full_body,
                        source_name=article.source_name,
                        feed_category=article.feed_category,
                        recent_titles=recent_titles,
                    )
                except Exception as exc:
                    print(f"  -> AI evaluation failed: {exc}")
                    continue

                if draft.is_duplicate:
                    print(f"  -> Skipped (duplicate of published story): {draft.skip_reason}")
                    if not dry_run:
                        mark_article_seen(article.url, article.title, article.source_name)
                    continue

                if not draft.is_newsworthy:
                    print(f"  -> Skipped (not newsworthy): {draft.skip_reason}")
                    if not dry_run:
                        mark_article_seen(article.url, article.title, article.source_name)
                    continue

                if quiet and not draft.is_breaking:
                    print("  -> Skipped during quiet hours (non-breaking).")
                    continue

                # 4-Layer Crisp Photo Waterfall
                photo_res = collect_photo_candidates(
                    article_url=article.url,
                    person_query=draft.person_query,
                    topic_query=draft.topic_query,
                    unsplash_query=draft.unsplash_query,
                    max_candidates=3,
                )
                primary_photo: Optional[str] = photo_res["primary"]  # type: ignore[assignment]
                print(f"  -> Photo candidates found: {len(photo_res['candidates'])} (primary: {primary_photo})")

                # Pre-crop & sharpen primary photo if found
                render_source: Optional[str] = None
                if primary_photo:
                    cropped_path = settings.PREVIEW_DIR / f"crop_{idx}.jpg"
                    try:
                        prepare_impact_photo(primary_photo, cropped_path)
                        render_source = str(cropped_path)
                    except Exception as exc:
                        print(f"  -> Crop warning (falling back to raw photo): {exc}")
                        render_source = primary_photo

                # Render 2x Retina 1080x1350 card
                card_path = settings.PREVIEW_DIR / f"voj_card_{idx}.png"
                render_news_card(
                    headline_markup=draft.card_headline,
                    output_path=card_path,
                    photo_source=render_source,
                    category=draft.category,
                    color_preset="default",
                    browser=browser,
                )

                # Source name ONLY (no URL link)
                caption = format_voj_caption(draft, source_name=article.source_name)

                if dry_run:
                    print(f"  -> [DRY-RUN] Card saved: {card_path}")
                    print(f"  -> [DRY-RUN] Category: {draft.category} | Preset: {draft.color_preset}")
                    print(f"  -> [DRY-RUN] Aththa Recommended: {draft.aththa_katha_recommended} ({draft.aththa_katha_reason})")
                    print(f"  -> [DRY-RUN] Caption:\n{caption}\n")
                    delivered += 1
                    continue

                # Save short draft ID + top 3 candidates before sending buttons
                draft_id = save_pending_draft(
                    {
                        "title": article.title,
                        "summary": article.summary,
                        "source_name": article.source_name,
                        "category": draft.category,
                        "color_preset": draft.color_preset,
                        "card_headline": draft.card_headline,
                        "facebook_post": draft.facebook_post,
                        "photo_candidates": photo_res["candidates"],
                        "person_query": draft.person_query,
                        "topic_query": draft.topic_query,
                        "unsplash_query": draft.unsplash_query,
                        "aththa_katha_recommended": draft.aththa_katha_recommended,
                        "aththa_katha_reason": draft.aththa_katha_reason,
                    }
                )

                # Deliver to Telegram, and ONLY mark seen after confirmed delivery
                try:
                    send_voj_draft(
                        image_path=card_path,
                        caption=caption,
                        draft_id=draft_id,
                        aththa_recommended=draft.aththa_katha_recommended,
                        aththa_reason=draft.aththa_katha_reason,
                    )
                    mark_article_seen(article.url, article.title, article.source_name)
                    recent_titles.append(
                        f"{article.title}  ||  {draft.card_headline.replace('**', '').strip()}"
                    )
                    delivered += 1
                    print(f"  -> Sent to Telegram! (draft_id={draft_id})")
                except Exception as exc:
                    print(f"  -> Telegram delivery failed (article NOT marked seen): {exc}")
        finally:
            browser.close()

    print(f"\n[main] Pipeline finished. Delivered: {delivered}/{limit}")


def run_manual_submission(dry_run: bool = False) -> None:
    submit_file = settings.MANUAL_INPUT_DIR / "submit.json"
    if not submit_file.exists():
        raise FileNotFoundError(f"Manual submission file not found: {submit_file}")

    payload = json.loads(submit_file.read_text(encoding="utf-8"))
    page_mode = (payload.get("page") or "voj").strip().lower()
    post_text = (payload.get("post_text") or "").strip()
    user_headline = (payload.get("headline") or "").strip()
    user_category = (payload.get("category") or "").strip()
    photo_override = (payload.get("photo_override") or "").strip()
    source_name = (payload.get("source_name") or "").strip()

    if not post_text:
        raise ValueError("manual_input/submit.json has empty 'post_text'.")

    meta = extract_manual_submission_meta(
        user_text=post_text,
        page_mode="aththa" if page_mode == "aththa" else "voj",
        user_headline=user_headline,
    )
    category = user_category or meta.category

    if photo_override:
        candidates = [photo_override]
        primary_photo: Optional[str] = photo_override
    else:
        photo_res = collect_photo_candidates(
            person_query=meta.person_query,
            topic_query=meta.topic_query,
            unsplash_query=meta.unsplash_query,
            max_candidates=3,
        )
        candidates = photo_res["candidates"]  # type: ignore[assignment]
        primary_photo = photo_res["primary"]  # type: ignore[assignment]

    # Assemble caption with user's exact text + Sinhala source credit only
    parts = [post_text]
    if source_name:
        parts.append(f"(මූලාශ්‍රය: {source_name})")
    caption = "\n\n".join(parts)

    if page_mode == "aththa":
        if not primary_photo:
            raise RuntimeError("No photo found for Aththa Katha manual submission. Set 'photo_override' in submit.json.")
        out_img = settings.PREVIEW_DIR / "manual_aththa.jpg"
        prepare_impact_photo(primary_photo, out_img)
        if dry_run:
            print(f"[DRY-RUN Manual Aththa] Saved clean photo: {out_img}\n\n{caption}")
            return
        send_aththa_draft(image_path=out_img, caption=caption)
        print("[manual] Sent clean Aththa Katha draft to Telegram!")
        return

    # Voice of Justice manual card
    render_source = None
    if primary_photo:
        crop_path = settings.PREVIEW_DIR / "manual_crop.jpg"
        prepare_impact_photo(primary_photo, crop_path)
        render_source = str(crop_path)

    out_card = settings.PREVIEW_DIR / "manual_voj_card.png"
    render_news_card(
        headline_markup=meta.card_headline,
        output_path=out_card,
        photo_source=render_source,
        category=category,
        color_preset=meta.color_preset,
    )

    if dry_run:
        print(f"[DRY-RUN Manual VOJ] Saved card: {out_card}\n\n{caption}")
        return

    draft_id = save_pending_draft(
        {
            "title": user_headline or meta.card_headline,
            "summary": post_text,
            "source_name": source_name or "Manual Submission",
            "category": category,
            "color_preset": meta.color_preset,
            "card_headline": meta.card_headline,
            "facebook_post": post_text,
            "photo_candidates": candidates,
            "person_query": meta.person_query,
            "topic_query": meta.topic_query,
            "unsplash_query": meta.unsplash_query,
            "aththa_katha_recommended": False,
            "aththa_katha_reason": "",
        }
    )
    send_voj_draft(image_path=out_card, caption=caption, draft_id=draft_id)
    print(f"[manual] Sent Voice of Justice manual draft to Telegram! (draft_id={draft_id})")


def main() -> None:
    parser = argparse.ArgumentParser(description="Sri Lanka Social Media Automation Pipeline")
    parser.add_argument("--dry-run", action="store_true", help="Render locally to output/preview without sending to Telegram.")
    parser.add_argument("--limit", type=int, default=settings.MAX_ARTICLES_PER_RUN, help="Max drafts to generate in this run.")
    parser.add_argument("--manual", action="store_true", help="Process manual_input/submit.json instead of RSS feeds.")
    parser.add_argument("--ignore-quiet-hours", action="store_true", help="Bypass Asia/Colombo quiet hours (useful for testing).")
    args = parser.parse_args()

    if args.manual:
        run_manual_submission(dry_run=args.dry_run)
    else:
        run_automated_pipeline(
            dry_run=args.dry_run,
            limit=args.limit,
            ignore_quiet_hours=args.ignore_quiet_hours,
        )


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)