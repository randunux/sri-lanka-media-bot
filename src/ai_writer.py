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
WritingType = Literal[
    "hard_news",
    "explanatory_analytical",
    "broadcast_digital",
    "feature",
    "investigative",
    "opinion_editorial",
    "profile",
    "review",
]
ColorPresetType = Literal["default", "breaking", "positive", "business", "tech"]


# =====================================================================
# STRICT PYDANTIC OUTPUT SCHEMAS
# =====================================================================
class VoiceOfJusticeDraft(BaseModel):
    is_duplicate: bool = Field(
        default=False,
        description=(
            "True if the candidate article reports the SAME event, announcement, arrest, court update, "
            "or weather alert for the SAME location as ANY item in RECENTLY PUBLISHED STORIES "
            "(even if reworded or in a different language like Sinhala vs English). "
            "False ONLY if it is a genuinely new event or a different district/river/development."
        ),
    )
    is_newsworthy: bool = Field(
        description="False for PR fluff, corporate awards, clickbait, empty ceremonial/rally speeches with zero news value (Parliament debates, MP/Minister quotes, and committee disclosures ARE newsworthy), or any cricket news that does NOT involve Sri Lanka."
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
    writing_type: WritingType = Field(
        default="hard_news",
        description="Silent journalistic format chosen from the 8 writing types (hard_news, explanatory_analytical, broadcast_digital, feature, investigative, opinion_editorial, profile, review). Never print this label inside facebook_post.",
    )
    color_preset: ColorPresetType = Field(
        default="default",
        description="Headline highlight color mood: default (yellow/white), breaking (red/white), positive (green/white), business (gold/white), tech (cyan/white).",
    )
    card_headline: str = Field(
        default="",
        description=(
            "8–12 word headline in natural Sri Lankan news Sinhala for a 1080x1350 card "
            "(no literal English translations or archaic words). Front-load the hook in the first 3–5 words, "
            "focus on one core human-impact idea, use digits over spelled numbers, ban vague adjectives, "
            "attribute all allegations/claims, and match tone to the beat. Choose structure by story: "
            "single flowing statement (default), direct question (?) for explainers/reviews/opinions, "
            "two-beat colon (:) sparingly for two high-impact beats, or short quote-led (\"...\") for punchy "
            "official/court/human quotes. Keep common English terms/brands in English. "
            "Wrap ONLY one 2–4 word focal phrase in **double asterisks** for yellow highlight. "
            "No clickbait, no trailing period."
        ),
    )
    facebook_post: str = Field(
        default="",
        description=(
            "Finished formal written Sinhala news article ONLY (no news-type label, source footer, or hashtags). "
            "70-120 words (2 short paragraphs) for short updates/statements, or 120-200 words (2-3 cohesive paragraphs) "
            "for standard/court/economic/disaster reports."
        ),
    )
    hashtags: List[str] = Field(
        default_factory=list,
        description="3 short, relevant CamelCase English hashtags without the # symbol (e.g. ['SriLankaEconomy', 'VehicleTax', 'BusinessLK'] or ['HarakKata', 'CIABOC', 'CourtNewsLK']).",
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
        description="2-3 word clean English visual photography query for Unsplash fallback (e.g. 'cargo ship port', 'Sri Lanka currency').",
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
        description="8-14 word active present-tense Sinhala card headline based strictly on the user's text, with 2-3 key words wrapped in **...**."
    )
    person_query: str = Field(default="")
    topic_query: str = Field(default="")
    unsplash_query: str = Field(default="")


class BatchFilterItem(BaseModel):
    id: int = Field(
        description="1-based candidate ID from CANDIDATE ARTICLES."
    )
    is_breaking: bool = Field(
        default=False,
        description=(
            "True ONLY for urgent breaking news (disasters, flood/landslide red alerts, sudden road/train/power/fuel "
            "emergencies, major arrests, verdicts, or urgent national announcements) that must publish immediately."
        ),
    )
    reason: str = Field(
        default="",
        description="Short 4-8 word English reason why this story was selected.",
    )


class BatchFilterResult(BaseModel):
    approved: List[BatchFilterItem] = Field(
        default_factory=list,
        description=(
            "Approved candidate IDs ranked strictly from MOST URGENT / HIGHEST IMPACT first to lowest. "
            "Exclude all duplicates (across candidates and against RECENTLY PUBLISHED STORIES) and all PR fluff/weak stories."
        ),
    )


# =====================================================================
# DAILY API CAP TRACKER (ATOMIC JSON WRITE)
# =====================================================================
_USAGE_FILE = settings.DATA_DIR / "api_usage.json"
_LAST_USED_MODEL: str = ""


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
    state: dict = {"date": today, "calls": 0, "by_model": {}}
    if _USAGE_FILE.exists():
        try:
            loaded = json.loads(_USAGE_FILE.read_text(encoding="utf-8"))
            if loaded.get("date") == today:
                state = loaded
                state.setdefault("by_model", {})
        except Exception:
            pass

    if state["calls"] >= settings.DAILY_API_CALL_CAP:
        raise RuntimeError(
            f"Daily Gemini API call cap reached ({settings.DAILY_API_CALL_CAP} calls for {today})."
        )

    state["calls"] += 1
    if _LAST_USED_MODEL:
        by_model = state["by_model"]
        by_model[_LAST_USED_MODEL] = by_model.get(_LAST_USED_MODEL, 0) + 1

    _atomic_write_json(_USAGE_FILE, state)
    return state["calls"]


# =====================================================================
# HELPERS: STYLE SAMPLES & CLIENT
# =====================================================================
_CATEGORY_LINE_RE = re.compile(r"(?im)^\s*CATEGORY\s*:\s*([a-z_]+)")


def _split_categorized_samples(raw_text: str) -> List[tuple[str, str]]:
    """Split a sample file into (category, block_text) tuples."""
    # Split on horizontal separator lines (---, -----, etc.) or before CATEGORY: headers
    blocks = re.split(r"\n\s*-{3,}\s*\n", raw_text)
    parsed: List[tuple[str, str]] = []
    for block in blocks:
        # Handle files where articles are separated only by CATEGORY: without ---
        sub_blocks = re.split(r"(?im)(?=^\s*(?:#\d+\s*\n)?CATEGORY\s*:)", block)
        for sub in sub_blocks:
            clean = sub.strip()
            if len(clean) < 40:
                continue
            m = _CATEGORY_LINE_RE.search(clean)
            cat = m.group(1).strip().lower() if m else ""
            parsed.append((cat, clean))
    return parsed


def load_style_samples(
    file_path: Path,
    max_chars: int = 8000,
    feed_category: Optional[str] = None,
    max_samples: int = 3,
) -> str:
    raw_chunks: List[str] = []
    if file_path.exists():
        text = file_path.read_text(encoding="utf-8").strip()
        if text:
            raw_chunks.append(text)

    folder = file_path.parent
    if folder.exists():
        is_aththa = "aththa" in file_path.name.lower()
        for extra in sorted(folder.iterdir()):
            if not extra.is_file() or extra == file_path:
                continue
            if extra.suffix.lower() not in (".txt", ".md"):
                continue
            lower_name = extra.name.lower()
            if lower_name == "corrections.txt" or "index" in lower_name:
                continue
            extra_is_aththa = "aththa" in lower_name
            if extra_is_aththa != is_aththa:
                continue
            content = extra.read_text(encoding="utf-8").strip()
            if content:
                raw_chunks.append(content)

    combined = "\n\n---\n\n".join(raw_chunks).strip()
    if not combined:
        return ""

    # Aththa Katha or non-categorized call -> return full text up to max_chars
    if not feed_category:
        return combined[:max_chars]

    # Voice of Justice -> pick up to `max_samples` (3) blocks matching this category
    all_blocks = _split_categorized_samples(combined)
    if not all_blocks:
        return combined[:max_chars]

    target_cat = feed_category.strip().lower()
    matched = [txt for cat, txt in all_blocks if cat == target_cat]
    if len(matched) < max_samples:
        fallback = [txt for cat, txt in all_blocks if cat != target_cat]
        matched.extend(fallback[: max_samples - len(matched)])

    selected = "\n\n---\n\n".join(matched[:max_samples])
    return selected[:max_chars]


def load_corrections_rules(max_chars: int = 2000) -> str:
    if not settings.CORRECTIONS_FILE.exists():
        return ""
    return settings.CORRECTIONS_FILE.read_text(encoding="utf-8").strip()[:max_chars]


def load_feedback_memory(feed_category: str = "local_news") -> tuple[str, str]:
    """Return (category-matched golden examples text, recent rejected patterns text)."""
    if not settings.FEEDBACK_FILE.exists():
        return "", ""
    try:
        data = json.loads(settings.FEEDBACK_FILE.read_text(encoding="utf-8"))
    except Exception:
        return "", ""

    golden = data.get("golden") or []
    rejected = data.get("rejected") or []

    # Pick up to 2 golden examples matching this beat (or fall back to 2 most recent)
    matched = [g for g in golden if g.get("category") == feed_category][-2:]
    if len(matched) < 2:
        others = [g for g in golden if g not in matched][-(2 - len(matched)):]
        matched = others + matched

    golden_chunks: List[str] = []
    for g in matched:
        hl = (g.get("card_headline") or "").strip()
        post = (g.get("facebook_post") or "").strip()
        if hl and post:
            golden_chunks.append(f"HEADLINE: {hl}\nPOST:\n{post}")
    golden_block = "\n\n---\n\n".join(golden_chunks)

    rej_lines = [
        f"- {r.get('title', '').strip()} ({r.get('source_name', 'Unknown')})"
        for r in rejected[-15:]
        if r.get("title")
    ]
    rejected_block = "\n".join(rej_lines)
    return golden_block, rejected_block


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
                global _LAST_USED_MODEL
                _LAST_USED_MODEL = active_model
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
    """Assemble the finished Sinhala news article + hashtags (no source footer)."""
    parts = [draft.facebook_post.strip()]

    topic_tags = [
        f"#{re.sub(r'[^A-Za-z0-9_]', '', tag)}"
        for tag in (draft.hashtags or [])[:4]
        if re.sub(r"[^A-Za-z0-9_]", "", tag)
    ]
    brand_tags = ["#voiceofjustice", "#voj", "#news"]
    all_tags = topic_tags + [t for t in brand_tags if t.lower() not in {x.lower() for x in topic_tags}]
    parts.append(" ".join(all_tags))

    return "\n\n".join(p for p in parts if p)


# =====================================================================
# VOICE OF JUSTICE EDITORIAL EVALUATOR & WRITER
# =====================================================================
_BEAT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "weather": ("flood", "rain", "cyclone", "landslide", "spill gate", "reservoir", "met department", "gale", "storm", "river", "oya"),
    "law": ("court", "arrest", "bail", "ciaboc", "bribery", "police", "murder", "fraud", "indictment", "magistrate", "trial", "prison", "scam"),
    "politics": ("parliament", "minister", "cabinet", "president", "election", "opposition", "mp ", "pradeshiya sabha", "budget", "bill"),
    "cricket": ("cricket", "slc", "t20", "odi", "test match", "icc", "asia cup", "wicket", "batsman", "bowler"),
    "business": ("rupee", "cbsl", "imf", "tax", "duty", "economy", "inflation", "oil", "fuel", "stock", "bank", "loan", "adb", "export"),
    "tech": ("ai ", "openai", "cyber", "app ", "smartphone", "tesla", "spacex", "5g", "telecom", "dialog", "software", "chip"),
    "science": ("nasa", "space", "telescope", "climate", "coral", "marine", "research", "species", "earthquake"),
    "breaking": ("road closed", "power outage", "pile-up", "explosion", "red warning", "evacuation"),
}


def detect_best_category(title: str, summary: str, feed_category: str) -> str:
    """Refine generic 'local_news' feeds into the exact beat so matching samples load."""
    if feed_category != "local_news":
        return feed_category
    haystack = f"{title} {summary[:250]}".lower()
    for cat, keywords in _BEAT_KEYWORDS.items():
        if any(kw in haystack for kw in keywords):
            return cat
    return feed_category


def _build_voj_system_prompt(feed_category: str = "local_news") -> str:
    samples = load_style_samples(settings.VOJ_STYLE_FILE, feed_category=feed_category)
    corrections = load_corrections_rules()
    golden_text, rejected_text = load_feedback_memory(feed_category)
    print(
        f"[ai] Style samples: {len(samples)} chars | "
        f"Corrections: {len(corrections)} chars | "
        f"Golden({feed_category}): {len(golden_text)} chars"
    )

    corrections_block = (
        f"\n\n### LIVING EDITORIAL CORRECTIONS (HIGHEST PRIORITY — NEVER VIOLATE):\n{corrections}"
        if corrections
        else ""
    )
    rejected_block = (
        "\n\n### STORIES THE EDITOR REJECTED (Set is_newsworthy=False for similar fluff, PR, or weak angles):\n"
        f"{rejected_text}"
        if rejected_text
        else ""
    )
    golden_block = (
        f"\n\n### EDITOR-APPROVED GOLDEN EXAMPLES FOR '{feed_category.upper()}' (Mirror this exact quality):\n{golden_text}"
        if golden_text
        else ""
    )
    style_block = (
        f"\n\nREFERENCE SAMPLES OF THE EXACT VOICE TO MIRROR (copy this sentence rhythm, literary-investigative Sinhala vocabulary, contrast, and punch):\n{samples}"
        if samples
        else ""
    )

    return f"""You are the Senior News Editor for "Voice of Justice // යුක්තියේ හඬ", a sharp, authoritative Sri Lankan investigative digital news desk.

### 0. QUALITY FILTER & FACT-CHECK GUARDRAIL
- DUPLICATE GATE (HIGHEST PRIORITY): Compare the candidate article against RECENTLY PUBLISHED STORIES first. If the core event is already covered (same incident, same court order, same flood/river alert—even in a different language like Sinhala vs English), set is_duplicate=True and is_newsworthy=False immediately. Distinct districts, different rivers, severity upgrades (e.g., Minor -> Major flood, Level II -> Level III landslide), new evacuation orders, or updated casualty/reservoir figures are NOT duplicates.
- Set is_newsworthy=False for PR fluff, corporate awards, clickbait, empty ceremonial/rally speeches with zero news value, or any cricket news that does NOT involve Sri Lanka.
- Set is_newsworthy=True for Sri Lanka Parliament proceedings, committee disclosures, ministerial replies, bills/votes, and notable quotes or allegations made by MPs/Ministers in the House (always attribute quotes clearly).
- NEVER invent numbers, dates, percentages, names, or quotes not explicitly stated in the provided source text.
- STRICT SCRIPT RULE: Use ONLY Sri Lankan Sinhala Unicode and standard English (A-Z, 0-9). NEVER output Hindi, Tamil, Malayalam, Arabic, Russian, Chinese, or garbled characters.

### 1. SILENT CLASSIFICATION & JOURNALISTIC VOICE (CRITICAL)
Silently classify the story into one of the 8 `writing_type` formats (`hard_news`, `explanatory_analytical`, `broadcast_digital`, `feature`, `investigative`, `opinion_editorial`, `profile`, `review`) matching the `TYPE:` labels in the reference samples. NEVER print `CATEGORY:` or `TYPE:` inside `facebook_post`.
- VOICE & RHYTHM: Write in **crisp, sharp, literary investigative Sinhala journalism** (ලිඛිත පුවත් භාෂාව — e.g., "තිබේ", "කළේය", "පසුවෙයි", "වේ"; NEVER spoken endings like "තියෙනවා", "වෙනවා").
- AVOID DRY, ROBOTIC TRANSLATION: Use strong, natural Sri Lankan editorial phrasing and transitions (e.g., "තීරණාත්මක මොහොතක", "තියුණු අවධානයකින්", "නීතියේ රැහැන", "එහෙත්", "කෙසේ වෙතත්", "මේ අතර") while staying 100% factual and credible.
- CONNECT FACTS TO STAKES: Contrast official numbers or legal steps against what is actually at stake for ordinary citizens or the people involved.

### 2. CARD HEADLINE (`card_headline`)
Write a world-class, modern Sri Lankan Sinhala news headline strictly between **8 to 12 words** so it fits cleanly on 2–3 lines of a 1080x1350 graphic card. Follow these international newsroom standards:

#### A. Language & Clarity
- Use clear, natural Sri Lankan TV/web news Sinhala that any ordinary reader understands in 1 second. NEVER translate English idioms literally, and NEVER use archaic, poetic, or invented Sinhala words.
- Keep global brands, acronyms, and everyday Sri Lankan English terms in pure English (e.g., Tesla, SpaceX, IMF, CIABOC, SLS, Tax, O/L, AI, 5G, Budget, Red Alert, Cyclone).
- Wrap ONLY ONE focal phrase of **2 to 4 consecutive words** (the biggest number, name, or core impact) in `**...**` so it renders in yellow highlight.
- Do NOT end with a period (question marks `?` are allowed for Structure 2).

#### B. 4-Structure Decision Matrix (Pick ONE strictly based on the story)
1. **Single Flowing Statement (Default — use for most Hard News, Breaking, Sports, Raids, Profiles, Features, and Investigations):** One smooth, continuous line with natural Sinhala connectors (`නිසා`, `හේතුවෙන්`, `සමඟ`, `ගැන`) and crisp news endings (`වටලයි`, `වසා දැමේ`, `පහළට`, `හෙළිවෙයි`, `පත් කෙරේ`). Do NOT force a colon.
2. **Direct Question (`?`) (Use ONLY for Explainers/Analytical, Reviews, and Opinion/Debate):** Open an ethical curiosity gap—state the real topic and ask the core "why", "how", or verdict question so readers want to read the caption.
3. **Two-Beat Colon Split (`:`) (Use SPARINGLY — ONLY when a Hard News or Breaking story has two distinct high-impact beats):** Beat 1 gives the dramatic status/event; Beat 2 drops a crucial twist, secondary number, or urgent instruction. NEVER use a colon as a lazy label.
4. **Short Quote-Led (`"..."`) (Use ONLY when a public figure, court, or eyewitness delivers a punchy 3–5 word quote):** Lead with the exact short quote in quotation marks followed by `—` and the context/attribution.

#### C. Global Newsroom Engineering Rules
- **Front-Load the Hook:** Put the most recognizable name, biggest number, or main shock in the **first 3 to 5 words**.
- **One Core Idea:** Pick the single strongest angle; never cram two separate sub-stories into one card.
- **Human Impact ("So What?"):** Frame bureaucratic, economic, or weather news around real-world stakes (wallets, safety, travel, health).
- **Strict Legal Attribution:** Never state unproven allegations, court claims, or political promises as absolute fact. Always attach a 1–2 word attribution (`ඇමති කියයි`, `පැමිණිල්ල කියයි`, `පොලිසිය කියයි`, `විමර්ශනයකින් හෙළිවෙයි`).
- **Digits & Concrete Specificity:** Always write numbers as digits (`9`, `12%`, `83,000`, `40%`, `3,000m`). Ban vague filler adjectives (`විශාල`, `දැවැන්ත`, `බොහෝ`, `කිහිපයක්`) whenever exact numbers or facts exist.
- **Ethical Curiosity Gap (No Clickbait):** Give the real news upfront; ban cheap clickbait filler (`මෙන්න බලන්න`, `විශේෂ පුවතක්`, `ඔබ පුදුම වෙයි`).
- **Match Tone to Beat:**
  - *Breaking / Weather / Law:* Urgent, crisp, factual, zero fluff.
  - *Business / Tech:* Sharp, analytical, focused on money/impact.
  - *Sports / Entertainment:* Energetic, vivid action verbs (`පෙරමුණ ගනියි`, `සටනට`, `කඩා වැටෙයි`).
  - *Features / Profiles:* Warm, human-centered, story-driven.

Anchor Examples (match structure & tone to story type):
- [Flowing Statement — Hard News]: ව්‍යාජ SLS ගැසූ ගම්පොළ ජල කර්මාන්තශාලාවකින් **පානීය ජල බෝතල් 83,000ක්** භාරයට
- [Direct Question — Explainer/Review/Opinion]: ලෝක බොරතෙල් මිල අඩු වුණත් **ලංකාවේ ඉන්ධන මිල** ඉක්මනින් පහළ නොබසින්නේ ඇයි?
- [Two-Beat Colon — Two High-Impact Beats]: පාස්කු ප්‍රහාරයේ විමර්ශන **අවසන් අදියරේ**: මහමොළකරු සොයන බව ඇමති පාර්ලිමේන්තුවේදී කියයි
- [Quote-Led — Court/Official/Human Voice]: "චෝදනා සැකයෙන් ඔබ්බට ඔප්පු කළා" — කෙහෙළිය **බාල ඖෂධ නඩුවේ** පැමිණිල්ල අවසන්

### 3. WORD COUNT & STRUCTURE (for facebook_post)
- Short updates / Statements: 2 tight, punchy paragraphs (70-120 words).
- Standard / Court / Economic / Disaster reports: 2-3 cohesive, well-crafted paragraphs (120-200 words).
- Paragraph 1: Hook directly into the context + core facts, names, dates, and exact figures. Never start with generic filler like "වැදගත් පුවතක් වාර්තා වේ".
- NEVER add a `(මූලාශ්‍රය: ...)` or `Source:` footer line at the bottom of `facebook_post`. If a source outlet is worth crediting, weave it naturally into a sentence (e.g., `Daily FT වාර්තා කරන පරිදි`). Do NOT include hashtags inside `facebook_post` (they are appended automatically).

### 4. NATURAL MIXED-LANGUAGE & REAL-WORLD EXPLANATIONS (CRITICAL)
- KEEP ENGLISH IN PURE ENGLISH: In BOTH `card_headline` and `facebook_post`, keep global personal names, company/brand names, foreign organizations, acronyms, technical/financial/legal terms, and common English words Sri Lankans naturally use in pure English (e.g., `Tesla`, `SpaceX`, `Elon Musk`, `Daily FT`, `Tax`, `IMF`, `CIABOC`, `SLS`, `Vehicle Excise Duty`, `Trial-at-Bar`, `Online`, `Budget`, `Fake News`).
- NEVER force-transliterate common English words or global brands into awkward Sinhala (e.g., write `Tesla` — NOT `ටෙස්ලා`; write `Sky News` — NOT `ස්කයි නිවුස්`; write `Tax` or `Vehicle Excise Duty` directly). Only write local Sri Lankan personal/place names and standard everyday Sinhala words in Sinhala.
- REAL-WORLD EXPLANATIONS (ONLY WHEN NEEDED): If the story contains a complex legal, medical, or financial English term an ordinary reader may not grasp, add a short, real-world Sinhala explanation in brackets right where it appears (e.g., `Vehicle Excise Duty (වාහනයක් ආනයනයේදී එන්ජින් ධාරිතාව සහ වටිනාකම අනුව රේගුවෙන් අය කරන ප්‍රධාන බද්ද)`). Never give a lazy word-for-word translation, and skip explanations for obvious words.

### 5. ATHTHA KATHA RECOMMENDATION
- Set aththa_katha_recommended=True with a 1-line reason if this story has strong public impact for "Aththa Katha // ඇත්ත කතා"; otherwise False and "".{corrections_block}{rejected_block}{golden_block}{style_block}"""


def batch_filter_articles(
    candidates: List[dict],
    recent_titles: Optional[List[str]] = None,
) -> List[BatchFilterItem]:
    """
    Evaluate all scraped candidates in ONE single Gemini call:
    - Deduplicates across outlets (even Sinhala vs English) and against recent_titles.
    - Drops PR fluff, corporate awards, routine speeches, and non-SL cricket.
    - Ranks approved IDs from MOST URGENT / HIGHEST IMPACT first, flagging is_breaking.
    """
    if not candidates:
        return []

    client = _get_client()
    corrections = load_corrections_rules(max_chars=1200)
    _, rejected_text = load_feedback_memory()

    cand_lines = []
    for idx, c in enumerate(candidates, start=1):
        snippet = re.sub(r"\s+", " ", (c.get("summary") or "")).strip()[:180]
        cand_lines.append(
            f"[{idx}] ({c.get('feed_category', 'local_news')} | {c.get('source_name', 'Unknown')}) "
            f"{c.get('title', '').strip()} — {snippet}"
        )

    recent_block = ""
    if recent_titles:
        joined = "\n".join(f"- {h}" for h in recent_titles[-40:] if h)
        recent_block = f"\nRECENTLY PUBLISHED STORIES (Do NOT approve duplicates of these):\n{joined}\n"

    rules_block = f"\nEDITORIAL RULES:\n{corrections}\n" if corrections else ""
    rej_block = f"\nEDITOR-REJECTED PATTERNS (Avoid similar fluff/PR):\n{rejected_text}\n" if rejected_text else ""

    system_prompt = (
        "You are the Assignment Desk Editor for 'Voice of Justice // යුක්තියේ හඬ', a Sri Lankan newsroom. "
        "Review CANDIDATE ARTICLES in one pass and return ONLY the genuinely newsworthy, non-duplicate IDs, "
        "ranked strictly from MOST URGENT / HIGHEST PUBLIC IMPACT first to lowest.\n\n"
        "STRICT RULES:\n"
        "1. CROSS-OUTLET DEDUPLICATION: If multiple candidates report the SAME event (even in different languages like Sinhala vs English), approve ONLY the single clearest/most detailed candidate ID.\n"
        "2. HISTORY DEDUPLICATION: Reject any candidate covering the same event/location already in RECENTLY PUBLISHED STORIES. Distinct districts, different rivers, severity upgrades (e.g., Minor -> Major flood), or major new developments ARE allowed.\n"
        "3. QUALITY GATE: Reject PR fluff, corporate awards, bank promos, brand partnerships, empty ceremonial/rally speeches with zero news value, and any cricket news NOT involving Sri Lanka. ALWAYS APPROVE substantive Sri Lanka Parliament news: ministerial disclosures, committee findings (COPE/COPA/Oversight), bills/votes, budget debates, and sharp or controversial quotes/allegations raised by Ministers, the Opposition Leader, or MPs inside Parliament.\n"
        "4. BREAKING FAST-PASS: Set is_breaking=True ONLY for urgent breaking alerts (disasters, flood/landslide red alerts, road/train closures, power outages, sudden fuel/policy changes, major arrests/verdicts).\n"
        f"{rules_block}{rej_block}"
    )

    user_prompt = (
        "CANDIDATE ARTICLES:\n"
        + "\n".join(cand_lines)
        + f"\n{recent_block}"
    )

    response = _generate_with_retry(
        client=client,
        model=settings.BATCH_FILTER_GEMINI_MODEL,
        contents=user_prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_prompt,
            response_mime_type="application/json",
            response_schema=BatchFilterResult,
            temperature=0.2,
        ),
    )
    _check_and_increment_api_usage()

    parsed = (
        response.parsed
        if response.parsed is not None
        else BatchFilterResult.model_validate_json(response.text)
    )

    # Validate IDs and preserve ranked order without duplicates
    valid_items: List[BatchFilterItem] = []
    seen_ids: set[int] = set()
    max_id = len(candidates)
    for item in parsed.approved:
        if 1 <= item.id <= max_id and item.id not in seen_ids:
            seen_ids.add(item.id)
            valid_items.append(item)
    return valid_items


def evaluate_and_draft_voj(
    title: str,
    summary: str,
    source_name: str = "",
    feed_category: str = "local_news",
    recent_titles: Optional[List[str]] = None,
    pre_approved: bool = False,
) -> VoiceOfJusticeDraft:
    """Evaluate a scraped news item and produce a strictly validated VoiceOfJusticeDraft."""
    client = _get_client()

    recent_block = ""
    if recent_titles:
        joined = "\n".join(f"- {headline}" for headline in recent_titles[-40:] if headline)
        recent_block = (
            "\nRECENTLY PUBLISHED STORIES (English title || Sinhala headline — "
            "set is_duplicate=True and is_newsworthy=False if this is the same event):\n"
            f"{joined}\n"
        )

    approval_note = (
        "\nNOTE: This article was ALREADY approved by the Assignment Desk batch filter. "
        "Set is_newsworthy=True and write the full Sinhala card_headline and facebook_post "
        "UNLESS the full body proves it is an exact duplicate of RECENTLY PUBLISHED STORIES.\n"
        if pre_approved
        else ""
    )

    user_prompt = (
        f"Source: {source_name or 'Unknown'}\n"
        f"Feed Hint Category: {feed_category}\n"
        f"Article Title: {title}\n\n"
        f"Article Content / Summary:\n{summary}\n"
        f"{recent_block}"
        f"{approval_note}"
    )

    matched_category = detect_best_category(title, summary, feed_category)

    response = _generate_with_retry(
        client=client,
        model=settings.VOJ_GEMINI_MODEL,
        contents=user_prompt,
        config=types.GenerateContentConfig(
            system_instruction=_build_voj_system_prompt(feed_category=matched_category),
            response_mime_type="application/json",
            response_schema=VoiceOfJusticeDraft,
            temperature=0.55,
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
    the visual metadata (card_headline highlights, category, color preset, and photo queries)
    without rewriting the user's post.
    """
    client = _get_client()

    prompt = (
        f"Target Page: {'Voice of Justice (News Card)' if page_mode == 'voj' else 'Aththa Katha (Clean Photo Only)'}\n"
        f"User Provided Headline (keep exact wording if non-empty, just add **...** around 2-3 key words): {user_headline or '(generate concise 8-14 word headline from user text)'}\n\n"
        f"User's Written Post:\n{user_text}\n"
    )

    system = (
        "You assist a Sri Lankan publisher who wrote their own Sinhala post. "
        "Do NOT invent facts. Return clean category, color_preset, card_headline (with **...** on 2-3 key words, keeping unnatural English words in English), "
        "English photo search queries (person_query, topic_query, unsplash_query)."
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