from __future__ import annotations

import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import List, Literal, Optional

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from config import settings

CategoryType = Literal[
    "breaking",
    "local_news",
    "world_news",
    "business",
    "politics",
    "cricket",
    "tech",
    "law",
    "science",
    "weather",
]
ColorPresetType = Literal["default", "breaking", "positive", "business", "tech"]


# =====================================================================
# STRICT PYDANTIC OUTPUT SCHEMAS
# =====================================================================
class GlossaryItem(BaseModel):
    term: str = Field(description="The technical, economic, legal, or unfamiliar term used in the story.")
    simple_explanation: str = Field(
        description="Ultra-simple 1-sentence everyday Sinhala explanation an ordinary Sri Lankan immediately understands."
    )


class VoiceOfJusticeDraft(BaseModel):
    is_newsworthy: bool = Field(
        description="False for PR fluff, corporate awards, clickbait, routine political speeches with zero concrete action, or non-Sri-Lanka cricket."
    )
    skip_reason: str = Field(
        default="",
        description="Short English reason if is_newsworthy is False; empty string if True.",
    )
    is_breaking: bool = Field(
        default=False,
        description="True ONLY for major urgent breaking news (e.g., sudden policy/fuel/rate change, disaster, major resignation/arrest).",
    )
    category: CategoryType = Field(
        default="local_news",
        description="Best matching category tag for the card.",
    )
    color_preset: ColorPresetType = Field(
        default="default",
        description="Headline highlight color mood: default (yellow/white), breaking (red/white), positive (green/white for good news/SL cricket wins), business (gold/white), tech (cyan/white).",
    )
    card_headline: str = Field(
        default="",
        description="Punchy 10-16 word Sinhala card headline with Natural Mixed English where appropriate, wrapping the 2-3 most impactful words in **...** markup.",
    )
    facebook_post: str = Field(
        default="",
        description="Detailed, comprehensive Sri Lankan Sinhala Facebook news report (4-6 clear paragraphs, 150-240 words) covering exact locations/cities, dates, figures, who is involved, what happened, and real-life public impact. Never write a 1-sentence headline summary. Do NOT include the glossary block here.",
    )
    glossary: List[GlossaryItem] = Field(
        default_factory=list,
        description="1-2 hard technical/economic/legal/medical terms explained simply in Sinhala. Return an empty list [] for simple everyday stories.",
    )
    person_query: str = Field(
        default="",
        description="Full English name of the main public figure or Sri Lankan cricketer in the story (for portrait lookup), or empty string if none.",
    )
    topic_query: str = Field(
        default="",
        description="2-3 word English topic phrase for local/Wikimedia visual lookup (e.g. 'Colombo Port', 'Central Bank Sri Lanka').",
    )
    unsplash_query: str = Field(
        default="",
        description="2-3 word clean English visual photography query for Unsplash portrait fallback (e.g. 'cargo ship port', 'Sri Lanka currency').",
    )
    aththa_katha_recommended: bool = Field(
        default=False,
        description="True if this story has strong public impact/emotion that would make a high-engagement 'ඇත්ත කතා' commentary post.",
    )
    aththa_katha_reason: str = Field(
        default="",
        description="If aththa_katha_recommended is True, a sharp 1-line Sinhala or English reason why it affects ordinary people; otherwise empty string.",
    )


class ManualCardMeta(BaseModel):
    category: CategoryType = Field(default="local_news")
    color_preset: ColorPresetType = Field(default="default")
    card_headline: str = Field(
        description="10-16 word card headline based strictly on the user's text, with 2-3 key words wrapped in **...**."
    )
    glossary: List[GlossaryItem] = Field(default_factory=list)
    person_query: str = Field(default="")
    topic_query: str = Field(default="")
    unsplash_query: str = Field(default="")


# =====================================================================
# DAILY API CAP TRACKER (ATOMIC JSON WRITE)
# =====================================================================
_USAGE_FILE = settings.DATA_DIR / "api_usage.json"


def _atomic_write_json(path: Path, data: dict) -> None:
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


def _check_and_increment_api_usage() -> int:
    today = settings.now_sl().strftime("%Y-%m-%d")
    state = {"date": today, "calls": 0}
    if _USAGE_FILE.exists():
        try:
            loaded = json.loads(_USAGE_FILE.read_text(encoding="utf-8"))
            if loaded.get("date") == today:
                state = loaded
        except Exception:
            pass

    if state["calls"] >= settings.DAILY_API_CALL_CAP:
        raise RuntimeError(
            f"Daily Gemini API call cap reached ({settings.DAILY_API_CALL_CAP} calls for {today})."
        )

    state["calls"] += 1
    _atomic_write_json(_USAGE_FILE, state)
    return state["calls"]


# =====================================================================
# HELPERS: STYLE SAMPLES & CLIENT
# =====================================================================
def load_style_samples(file_path: Path, max_chars: int = 3500) -> str:
    if not file_path.exists():
        return ""
    text = file_path.read_text(encoding="utf-8").strip()
    if not text:
        return ""
    return text[:max_chars]


def _get_client() -> genai.Client:
    if not settings.GEMINI_API_KEY:
        raise ValueError("GEMINI_API_KEY is missing in .env or environment variables.")
    return genai.Client(api_key=settings.GEMINI_API_KEY)


_EXHAUSTED_MODELS: set[str] = set()


def _generate_with_retry(
    client: genai.Client,
    model: str,
    contents: str,
    config: types.GenerateContentConfig,
    max_retries_per_model: int = 1,
):
    """
    Try the primary model first. On daily quota exhaustion (429 PerDay),
    immediately skip that model for the rest of the run and fall back to
    the next free-tier Gemini model. On 503 overload, retry once then fall back.
    """
    model_chain: List[str] = [model] + [
        m for m in settings.GEMINI_FALLBACK_MODELS if m != model
    ]
    last_exc: Optional[Exception] = None

    for active_model in model_chain:
        if active_model in _EXHAUSTED_MODELS:
            continue

        for attempt in range(max_retries_per_model + 1):
            try:
                res = client.models.generate_content(
                    model=active_model,
                    contents=contents,
                    config=config,
                )
                if active_model != model:
                    print(f"  -> Used fallback model: {active_model}")
                return res
            except Exception as exc:
                last_exc = exc
                err_text = str(exc)
                err_upper = err_text.upper()

                # Daily quota hit -> don't retry, mark exhausted & jump straight to next model
                if "429" in err_upper or "RESOURCE_EXHAUSTED" in err_upper:
                    if "PERDAY" in err_upper or "PER_DAY" in err_upper or "DAILY" in err_upper:
                        print(f"  -> {active_model} daily quota reached, switching to fallback...")
                        _EXHAUSTED_MODELS.add(active_model)
                        break
                    # Per-minute limit (RPM) -> brief pause then fallback
                    print(f"  -> {active_model} rate-limited (429), switching to fallback...")
                    time.sleep(2)
                    break

                # Temporary server demand spike (503) -> 1 quick retry, then fallback
                if any(code in err_upper for code in ("503", "UNAVAILABLE", "OVERLOADED")):
                    if attempt < max_retries_per_model:
                        print(f"  -> {active_model} busy (retrying in 3s)...")
                        time.sleep(3)
                        continue
                    print(f"  -> {active_model} unavailable, switching to fallback...")
                    break

                raise

    if last_exc is not None:
        raise last_exc
    raise RuntimeError("No available Gemini models: all configured models are marked exhausted.")


# Allow ONLY: Sinhala Unicode + ZWJ, basic ASCII/English, common punctuation, and safe symbols/emojis
_FOREIGN_SCRIPT_RE = re.compile(
    r"[^\u0D80-\u0DFF\u200D\x20-\x7E\n\r\t‘’“”–—•…💡📰🔥✍️🎨]"
)


def sanitize_sinhala_english(text: str) -> str:
    """Remove accidental foreign-script characters (Hindi, Tamil, Cyrillic, CJK, etc.) and fix spacing."""
    if not text:
        return ""
    cleaned = _FOREIGN_SCRIPT_RE.sub("", text)
    # Collapse multiple spaces on the same line while preserving paragraph breaks
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    return cleaned.strip()


def format_voj_caption(draft: VoiceOfJusticeDraft, source_name: str = "") -> str:
    """Assemble the final Sinhala post text + optional Auto-Glossary + source name (no link)."""
    parts = [draft.facebook_post.strip()]

    if draft.glossary:
        glossary_lines = ["💡 සරලවම කිව්වොත්:"]
        for item in draft.glossary[:2]:
            glossary_lines.append(f"• {item.term} — {item.simple_explanation.strip()}")
        parts.append("\n".join(glossary_lines))

    if source_name:
        parts.append(f"📰 Source: {source_name.strip()}")

    return "\n\n".join(p for p in parts if p)


# =====================================================================
# VOICE OF JUSTICE EDITORIAL EVALUATOR & WRITER
# =====================================================================
def _build_voj_system_prompt() -> str:
    samples = load_style_samples(settings.VOJ_STYLE_FILE)
    style_block = (
        f"\n\nUSER'S OWN WRITING STYLE SAMPLES (mirror this rhythm, tone, and vocabulary):\n{samples}"
        if samples
        else ""
    )

    return f"""You are the Senior News Editor for "Voice of Justice // යුක්තියේ හඬ", a credible Sri Lankan digital news page.

STRICT EDITORIAL RULES:
1. QUALITY FILTER:
   - Set is_newsworthy=False for PR fluff, corporate awards, brand promos, clickbait, celebrity gossip, routine political speeches with zero concrete action, or any cricket news that does NOT involve Sri Lanka.
   - Set is_newsworthy=True for major Sri Lankan local news (economy, policy, law, society, public impact), major World news with global/SL relevance, and Sri Lanka cricket news.
2. DETAILED, NATURAL SRI LANKAN SINHALA REPORT (NEVER A SHORT 1-LINE SUMMARY):
   - Write a thorough, engaging 4–6 paragraph Facebook news report (around 150–240 words) in crisp, natural Sri Lankan Sinhala.
   - Lead immediately with the main takeaway, then unpack ALL concrete details from the article: exact cities/locations, dates, numbers, official statements, background context, and what it means for ordinary Sri Lankans.
   - Use short, mobile-friendly paragraphs separated by blank lines so it is easy to read on Facebook.
3. NATURAL MIXED-LANGUAGE RULE (CRITICAL):
   - Keep English words that look or sound unnatural when transliterated into Sinhala in pure English—such as global personal names, company/brand names, foreign organizations, technical/financial terms, and acronyms (e.g., "Berkshire Hathaway", "Warren Buffett", "IMF", "iPhone", "Repo Rate", "CBSL", "Tariff").
   - Apply this naturally in BOTH card_headline and facebook_post.
   - STRICT SCRIPT RULE: Use ONLY Sri Lankan Sinhala Unicode and standard English (A–Z, 0–9). NEVER output Hindi, Tamil, Malayalam, Arabic, Russian, Chinese, or unknown/garbled words. If you are unsure of a Sinhala spelling, use a simpler common Sinhala word or the standard English word.
4. FACT-CHECK GUARDRAIL:
   - NEVER invent numbers, dates, percentages, names, or quotes not explicitly stated in the provided source text.
5. CARD HEADLINE & HIGHLIGHTING:
   - card_headline must be 10–16 words, punchy, and easy to read on a 4:5 news card.
   - Wrap ONLY the 2–3 most impactful words (person's name, key number, or main action) inside **...** (e.g., "... **Warren Buffett** ... **අභාවප්‍රාප්ත වේ**").
6. AUTO-GLOSSARY RULE:
   - If the story uses technical, economic, legal, medical, or unfamiliar terms (e.g., Repo Rate, Inflation, Writ, Tariff, IMF EFF), populate glossary with 1–2 ultra-simple everyday Sinhala explanations.
   - If the story is simple everyday news, leave glossary as [].
7. ATHTHA KATHA RECOMMENDATION ONLY:
   - Check if this story strongly affects ordinary Sri Lankans and would make a great public commentary post on "Aththa Katha // ඇත්ත කතා".
   - Set aththa_katha_recommended=True and write a 1-line aththa_katha_reason if YES; otherwise False and "".{style_block}"""


def evaluate_and_draft_voj(
    title: str,
    summary: str,
    source_name: str = "",
    feed_category: str = "local_news",
    recent_titles: Optional[List[str]] = None,
) -> VoiceOfJusticeDraft:
    """Evaluate a scraped news item and produce a strictly validated VoiceOfJusticeDraft."""
    client = _get_client()

    recent_block = ""
    if recent_titles:
        joined = "\n".join(f"- {headline}" for headline in recent_titles[-15:] if headline)
        recent_block = (
            "\nRECENTLY PUBLISHED HEADLINES (if this article covers the EXACT SAME event "
            "even in a different language like Sinhala vs English, set is_newsworthy=False "
            "and skip_reason='Duplicate of recent story'):\n"
            f"{joined}\n"
        )

    user_prompt = (
        f"Source: {source_name or 'Unknown'}\n"
        f"Feed Hint Category: {feed_category}\n"
        f"Article Title: {title}\n\n"
        f"Article Content / Summary:\n{summary}\n"
        f"{recent_block}"
    )

    response = _generate_with_retry(
        client=client,
        model=settings.VOJ_GEMINI_MODEL,
        contents=user_prompt,
        config=types.GenerateContentConfig(
            system_instruction=_build_voj_system_prompt(),
            response_mime_type="application/json",
            response_schema=VoiceOfJusticeDraft,
            temperature=0.35,
        ),
    )
    _check_and_increment_api_usage()

    draft = (
        response.parsed
        if response.parsed is not None
        else VoiceOfJusticeDraft.model_validate_json(response.text)
    )
    draft.card_headline = sanitize_sinhala_english(draft.card_headline)
    draft.facebook_post = sanitize_sinhala_english(draft.facebook_post)
    for item in draft.glossary:
        item.term = sanitize_sinhala_english(item.term)
        item.simple_explanation = sanitize_sinhala_english(item.simple_explanation)
    return draft


# =====================================================================
# MANUAL SUBMISSION HELPER (PRESERVES USER'S OWN WRITING)
# =====================================================================
def extract_manual_submission_meta(
    user_text: str,
    page_mode: Literal["voj", "aththa"] = "voj",
    user_headline: str = "",
) -> ManualCardMeta:
    """
    Takes news or commentary written directly by the user and extracts ONLY
    the visual metadata (card_headline highlights, category, color preset, photo queries, optional glossary)
    without rewriting the user's post.
    """
    client = _get_client()

    prompt = (
        f"Target Page: {'Voice of Justice (News Card)' if page_mode == 'voj' else 'Aththa Katha (Clean Photo Only)'}\n"
        f"User Provided Headline (keep exact wording if non-empty, just add **...** around 2-3 key words): {user_headline or '(generate concise 10-15 word headline from user text)'}\n\n"
        f"User's Written Post:\n{user_text}\n"
    )

    system = (
        "You assist a Sri Lankan publisher who wrote their own Sinhala post. "
        "Do NOT invent facts. Return clean category, color_preset, card_headline (with **...** on 2-3 key words, keeping unnatural English words in English), "
        "optional glossary (1-2 hard terms only if present, else []), and English photo search queries (person_query, topic_query, unsplash_query)."
    )

    response = _generate_with_retry(
        client=client,
        model=settings.VOJ_GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_schema=ManualCardMeta,
            temperature=0.2,
        ),
    )
    _check_and_increment_api_usage()

    if response.parsed is not None:
        return response.parsed
    return ManualCardMeta.model_validate_json(response.text)