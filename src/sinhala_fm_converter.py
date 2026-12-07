from __future__ import annotations

import html
import re
from typing import List, Tuple

# Sinhala Unicode block + Zero-Width Joiner (used in rakaransaya/yansaya/rephaya)
SINHALA_RUN_RE = re.compile(r"([\u0D80-\u0DFF\u200D]+)")
HIGHLIGHT_RE = re.compile(r"\*\*(.+?)\*\*")

# Ordered replacement pairs: longer / combined sequences MUST come before single chars
_FM_REPLACEMENTS: List[Tuple[str, str]] = [
    # --- Special kombuwa + rakaransaya / yansaya combinations ---
    ("ක්‍රෝ", "fl%da"), ("ක්‍රො", "fl%d"), ("ක්‍රේ", "fl%a"), ("ක්‍රෙ", "fl%"),
    ("ප්‍රෝ", "fm%da"), ("ප්‍රො", "fm%d"), ("ප්‍රේ", "fm%a"), ("ප්‍රෙ", "fm%"),
    ("ත්‍රෝ", "f;%da"), ("ත්‍රො", "f;%d"), ("ත්‍රේ", "f;%a"), ("ත්‍රෙ", "f;%"),
    ("ග්‍රෝ", "f.%da"), ("ග්‍රො", "f.%d"), ("ග්‍රේ", "f.%a"), ("ග්‍රෙ", "f.%"),
    ("ශ්‍රෝ", "fY%da"), ("ශ්‍රො", "fY%d"), ("ශ්‍රේ", "fY%a"), ("ශ්‍රෙ", "fY%"),
    ("බ්‍රෝ", "fn%da"), ("බ්‍රො", "fn%d"), ("බ්‍රේ", "fn%a"), ("බ්‍රෙ", "fn%"),
    ("ද්‍රෝ", "føda"), ("ද්‍රො", "fød"), ("ද්‍රේ", "føa"), ("ද්‍රෙ", "fø"),
    ("ස්‍රෝ", "fi%da"), ("ස්‍රො", "fi%d"), ("ස්‍රේ", "fi%a"), ("ස්‍රෙ", "fi%"),
    ("ට්‍රෝ", "fg%da"), ("ට්‍රො", "fg%d"), ("ට්‍රේ", "fg%a"), ("ට්‍රෙ", "fg%"),
    ("ඩ්‍රෝ", "fv%da"), ("ඩ්‍රො", "fv%d"), ("ඩ්‍රේ", "fv%a"), ("ඩ්‍රෙ", "fv%"),

    # --- Special ශ්‍රී / ශ්‍රි / ්‍රි / ්‍රී ---
    ("ශ්‍රී", "Y%S"), ("ශ්‍රි", "Y%s"),
    ("ක්‍රී", "l%S"), ("ක්‍රි", "l%s"),
    ("ප්‍රී", "m%S"), ("ප්‍රි", "m%s"),
    ("ත්‍රී", ";%S"), ("ත්‍රි", ";%s"),
    ("ග්‍රී", ".%S"), ("ග්‍රි", ".%s"),
    ("බ්‍රී", "n%S"), ("බ්‍රි", "n%s"),
    ("ද්‍රී", "øS"), ("ද්‍රි", "øs"),
    ("ට්‍රී", "g%S"), ("ට්‍රි", "g%s"),
    ("ඩ්‍රී", "v%S"), ("ඩ්‍රි", "v%s"),
    ("ව්‍රී", "j%S"), ("ව්‍රි", "j%s"),

    # --- Rakaransaya (් + ZWJ + ර) & Yansaya (් + ZWJ + ය) ---
    ("ද්‍ර", "ø"),
    ("්\u200dර", "%"),
    ("්\u200dය", "H"),
    ("ර\u200d්", "¾"),

    # --- Precomposed kombuwa + vowel forms (ො, ෝ, ෞ, ෛ, ේ, ෙ) ---
    # ෝ (kombuwa + cons + da)
    ("කෝ", "flda"), ("ඛෝ", "fLda"), ("ගෝ", "f.da"), ("ඝෝ", "f>da"), ("ඟෝ", "fÕda"),
    ("චෝ", "fpda"), ("ඡෝ", "fPda"), ("ජෝ", "fcda"), ("ඣෝ", "fCda"), ("ඤෝ", "f[da"),
    ("ටෝ", "fgda"), ("ඨෝ", "fGda"), ("ඩෝ", "fvda"), ("ඪෝ", "fVda"), ("ණෝ", "fKda"),
    ("තෝ", "f;da"), ("ථෝ", "f:da"), ("දෝ", "foda"), ("ධෝ", "fOda"), ("නෝ", "fkda"), ("ඳෝ", "f|da"),
    ("පෝ", "fmda"), ("ඵෝ", "fMda"), ("බෝ", "fnda"), ("භෝ", "fNda"), ("මෝ", "fuda"), ("ඹෝ", "fUda"),
    ("යෝ", "fhda"), ("රෝ", "frda"), ("ලෝ", "f,da"), ("වෝ", "fjda"),
    ("ශෝ", "fYda"), ("ෂෝ", "fIda"), ("සෝ", "fida"), ("හෝ", "fyda"), ("ළෝ", "f<da"), ("ෆෝ", "f*da"),

    # ො (kombuwa + cons + d)
    ("කො", "fld"), ("ඛො", "fLd"), ("ගො", "f.d"), ("ඝො", "f>d"), ("ඟො", "fÕd"),
    ("චො", "fpd"), ("ඡො", "fPd"), ("ජො", "fcd"), ("ඣො", "fCd"), ("ඤො", "f[d"),
    ("ටො", "fgd"), ("ඨො", "fGd"), ("ඩො", "fvd"), ("ඪො", "fVd"), ("ණො", "fKd"),
    ("තො", "f;d"), ("ථො", "f:d"), ("දො", "fod"), ("ධො", "fOd"), ("නො", "fkd"), ("ඳො", "f|d"),
    ("පො", "fmd"), ("ඵො", "fMd"), ("බො", "fnd"), ("භො", "fNd"), ("මො", "fud"), ("ඹො", "fUd"),
    ("යො", "fhd"), ("රො", "frd"), ("ලො", "f,d"), ("වො", "fjd"),
    ("ශො", "fYd"), ("ෂො", "fId"), ("සො", "fid"), ("හො", "fyd"), ("ළො", "f<d"), ("ෆො", "f*d"),

    # ෞ (kombuwa + cons + D)
    ("කෞ", "flD"), ("ගෞ", "f.D"), ("චෞ", "fpD"), ("ජෞ", "fcD"), ("ටෞ", "fgD"),
    ("ඩෞ", "fvD"), ("ණෞ", "fKD"), ("තෞ", "f;D"), ("දෞ", "foD"), ("නෞ", "fkD"),
    ("පෞ", "fmD"), ("බෞ", "fnD"), ("භෞ", "fND"), ("මෞ", "fuD"), ("යෞ", "fhD"),
    ("රෞ", "frD"), ("ලෞ", "f,D"), ("වෞ", "fjD"), ("ශෞ", "fYD"), ("ෂෞ", "fID"),
    ("සෞ", "fiD"), ("හෞ", "fyD"), ("ළෞ", "f<D"), ("ෆෞ", "f*D"),

    # ෛ (double kombuwa + cons)
    ("කෛ", "ffl"), ("ගෛ", "ff."), ("චෛ", "ffp"), ("ජෛ", "ffc"), ("ටෛ", "ffg"),
    ("ඩෛ", "ffv"), ("තෛ", "ff;"), ("දෛ", "ffo"), ("නෛ", "ffk"), ("පෛ", "ffm"),
    ("බෛ", "ffn"), ("මෛ", "ffu"), ("යෛ", "ffh"), ("රෛ", "ffr"), ("ලෛ", "ff,"),
    ("වෛ", "ffj"), ("ශෛ", "ffY"), ("ෂෛ", "ffI"), ("සෛ", "ffi"), ("හෛ", "ffy"),

    # ේ (kombuwa + hal form — note precomposed top-loop hal glyphs)
    ("ඛේ", "fÇ"), ("චේ", "fÉ"), ("ටේ", "fÜ"), ("ඩේ", "fâ"), ("ධේ", "fè"),
    ("බේ", "fí"), ("මේ", "fï"), ("වේ", "fõ"), ("රේ", "f¾"),
    ("කේ", "fla"), ("ගේ", "f.a"), ("ඝේ", "f>a"), ("ඟේ", "fÕa"),
    ("ඡේ", "fPa"), ("ජේ", "fca"), ("ඣේ", "fCa"), ("ඤේ", "f[a"),
    ("ඨේ", "fGa"), ("ඪේ", "fVa"), ("ණේ", "fKa"),
    ("තේ", "f;a"), ("ථේ", "f:a"), ("දේ", "foa"), ("නේ", "fka"), ("ඳේ", "f|a"),
    ("පේ", "fma"), ("ඵේ", "fMa"), ("භේ", "fNa"), ("ඹේ", "fUa"),
    ("යේ", "fha"), ("ලේ", "f,a"),
    ("ශේ", "fYa"), ("ෂේ", "fIa"), ("සේ", "fia"), ("හේ", "fya"), ("ළේ", "f<a"), ("ෆේ", "f*a"),

    # ෙ (kombuwa + cons)
    ("කෙ", "fl"), ("ඛෙ", "fL"), ("ගෙ", "f."), ("ඝෙ", "f>"), ("ඟෙ", "fÕ"),
    ("චෙ", "fp"), ("ඡෙ", "fP"), ("ජෙ", "fc"), ("ඣෙ", "fC"), ("ඤෙ", "f["),
    ("ටෙ", "fg"), ("ඨෙ", "fG"), ("ඩෙ", "fv"), ("ඪෙ", "fV"), ("ණෙ", "fK"),
    ("තෙ", "f;"), ("ථෙ", "f:"), ("දෙ", "fo"), ("ධෙ", "fO"), ("නෙ", "fk"), ("ඳෙ", "f|"),
    ("පෙ", "fm"), ("ඵෙ", "fM"), ("බෙ", "fn"), ("භෙ", "fN"), ("මෙ", "fu"), ("ඹෙ", "fU"),
    ("යෙ", "fh"), ("රෙ", "fr"), ("ලෙ", "f,"), ("වෙ", "fj"),
    ("ශෙ", "fY"), ("ෂෙ", "fI"), ("සෙ", "fi"), ("හෙ", "fy"), ("ළෙ", "f<"), ("ෆෙ", "f*"),

    # --- Precomposed ී (diga ispilla) ---
    ("දී", "§"), ("ණී", "Œ"), ("ජී", "Ô"),
    ("ඛී", "Æ"), ("චී", "Ö"), ("ටී", "à"), ("ඩී", "ã"), ("ධී", "é"),
    ("බී", "î"), ("මී", "ó"), ("වී", "ù"), ("රී", "Í"),

    # --- Precomposed ි (ispilla) ---
    ("දි", "È"), ("ණි", "‚"), ("ජි", "ð"),
    ("ඛි", "Å"), ("චි", "Ñ"), ("ටි", "á"), ("ඩි", "ä"), ("ධි", "ê"),
    ("බි", "ì"), ("මි", "ñ"), ("වි", "ú"), ("රි", "ß"),

    # --- Precomposed ් (top-loop hal forms) ---
    ("ජ්", "Ê"),
    ("ඛ්", "Ç"), ("ච්", "É"), ("ට්", "Ü"), ("ඩ්", "â"), ("ධ්", "è"),
    ("බ්", "í"), ("ම්", "ï"), ("ව්", "õ"), ("ර්", "¾"),

    # --- Special ු / ූ (paapilla) ligatures ---
    ("දු", "ÿ"), ("දූ", "¥"), ("ඳූ", "ª"),
    ("රු", "re"), ("රූ", "rE"),
    ("ලු", "¨"), ("ලූ", "Æ"), ("ළු", "¿"),
    ("කු", "l="), ("කූ", "l+"),
    ("ඛු", "L="), ("ඛූ", "L+"),
    ("ගු", ".="), ("ගූ", ".+"),
    ("ඝු", ">="), ("ඝූ", ">+"),
    ("ඟු", "Õ="), ("ඟූ", "Õ+"),
    ("තු", ";="), ("තූ", ";+"),
    ("ථු", ":="), ("ථූ", ":+"),
    ("භු", "N="), ("භූ", "N+"),
    ("ශු", "Y="), ("ශූ", "Y+"),

    # --- Independent Vowels ---
    ("ආ", "wd"), ("ඇ", "we"), ("ඈ", "wE"), ("අ", "w"),
    ("ඉ", "b"), ("ඊ", "B"),
    ("ඌ", "W!"), ("උ", "W"),
    ("ඎ", "RD"), ("ඍ", "R"),
    ("ඒ", "ta"), ("ඓ", "ft"), ("එ", "t"),
    ("ඕ", "Ta"), ("ඖ", "TD"), ("ඔ", "T"),

    # --- Base Consonants ---
    ("ක", "l"), ("ඛ", "L"), ("ග", "."), ("ඝ", ">"), ("ඞ", "X"), ("ඟ", "Õ"),
    ("ච", "p"), ("ඡ", "P"), ("ජ", "c"), ("ඣ", "C"), ("ඤ", "["), ("ඥ", "{"),
    ("ට", "g"), ("ඨ", "G"), ("ඩ", "v"), ("ඪ", "V"), ("ණ", "K"), ("ඬ", "~"),
    ("ත", ";"), ("ථ", ":"), ("ද", "o"), ("ධ", "O"), ("න", "k"), ("ඳ", "|"),
    ("ප", "m"), ("ඵ", "M"), ("බ", "n"), ("භ", "N"), ("ම", "u"), ("ඹ", "U"),
    ("ය", "h"), ("ර", "r"), ("ල", ","), ("ව", "j"),
    ("ශ", "Y"), ("ෂ", "I"), ("ස", "i"), ("හ", "y"), ("ළ", "<"), ("ෆ", "*"),

    # --- Remaining Vowel Signs & Marks ---
    ("ා", "d"), ("ැ", "e"), ("ෑ", "E"),
    ("ි", "s"), ("ී", "S"),
    ("ු", "q"), ("ූ", "Q"),
    ("ෲ", "DD"), ("ෘ", "D"), ("ෟ", "D"),
    ("්", "a"),
    ("ං", "x"), ("ඃ", ":"),
    ("\u200d", ""),
]


def unicode_to_fm(text: str) -> str:
    """Convert a pure Sinhala Unicode string into FM/ASCII encoding (4u-Samantha)."""
    out = text
    for src, dst in _FM_REPLACEMENTS:
        if src in out:
            out = out.replace(src, dst)
    return out


def _render_mixed_segment(segment: str, highlighted: bool) -> str:
    """Split a text segment into Sinhala vs English/number runs and return safe HTML spans."""
    parts = SINHALA_RUN_RE.split(segment)
    html_chunks: List[str] = []
    hl_class = " hl" if highlighted else ""

    for part in parts:
        if not part:
            continue
        if SINHALA_RUN_RE.fullmatch(part):
            fm_text = unicode_to_fm(part)
            html_chunks.append(f'<span class="si{hl_class}">{html.escape(fm_text)}</span>')
        else:
            html_chunks.append(f'<span class="en{hl_class}">{html.escape(part)}</span>')

    return "".join(html_chunks)


def build_headline_html(headline_markup: str) -> str:
    """
    Convert a mixed Sinhala+English headline containing optional **highlight**
    markers into dual-font HTML spans (4u-Samantha for Sinhala, Montserrat Bold for English/numbers).
    """
    result: List[str] = []
    last_idx = 0

    for match in HIGHLIGHT_RE.finditer(headline_markup):
        if match.start() > last_idx:
            result.append(_render_mixed_segment(headline_markup[last_idx:match.start()], False))
        result.append(_render_mixed_segment(match.group(1), True))
        last_idx = match.end()

    if last_idx < len(headline_markup):
        result.append(_render_mixed_segment(headline_markup[last_idx:], False))

    return "".join(result)