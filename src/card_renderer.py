from __future__ import annotations

import base64
from contextlib import ExitStack
import html
import io
import mimetypes
import re
from pathlib import Path
from typing import Optional, Tuple
from urllib.parse import urlparse

from PIL import Image
from playwright.sync_api import Browser, sync_playwright

from config import settings


HIGHLIGHT_RE = re.compile(r"\*\*(.*?)\*\*")
SINHALA_RE = re.compile(r"[\u0D80-\u0DFF]")


def _render_unicode_segment(text: str, highlight: bool = False) -> str:
    chunks = []
    for word in re.split(r"(\s+)", text):
        if not word:
            continue
        if word.isspace():
            chunks.append(html.escape(word))
        else:
            css_class = "si" if SINHALA_RE.search(word) else "en"
            chunks.append(
                f'<span class="{css_class}">{html.escape(word)}</span>'
            )

    rendered = "".join(chunks)
    return f'<span class="hl">{rendered}</span>' if highlight else rendered


def build_unicode_headline_html(headline_markup: str) -> str:
    result = []
    last_idx = 0
    for match in HIGHLIGHT_RE.finditer(headline_markup):
        if match.start() > last_idx:
            result.append(
                _render_unicode_segment(headline_markup[last_idx:match.start()])
            )
        result.append(_render_unicode_segment(match.group(1), True))
        last_idx = match.end()
    if last_idx < len(headline_markup):
        result.append(_render_unicode_segment(headline_markup[last_idx:]))
    return "".join(result)


def _file_to_data_uri(path: Path) -> Optional[str]:
    if not path.exists() or not path.is_file():
        return None
    mime, _ = mimetypes.guess_type(str(path))
    if not mime:
        mime = "application/octet-stream"
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def _trimmed_png_data_uri(path: Path) -> Optional[str]:
    """
    Auto-trim empty transparent padding around logo.png and tag PNGs
    so they always render at their exact intended visual size.
    """
    if not path.exists() or not path.is_file():
        return None
    try:
        img = Image.open(path).convert("RGBA")
        bbox = img.getbbox()
        if bbox:
            img = img.crop(bbox)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        encoded = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/png;base64,{encoded}"
    except Exception:
        return _file_to_data_uri(path)


def _inspect_gradient(path: Path, default_height: int) -> Tuple[Optional[str], int]:
    """
    If gradient.png was exported as a full 4:5 canvas (e.g. 1080x1350),
    render it at full 1350px height instead of squishing it into the bottom.
    """
    if not path.exists() or not path.is_file():
        return None, max(default_height, 850)
    try:
        with Image.open(path) as img:
            w, h = img.size
        # Full-canvas portrait overlay -> span full 1350px height
        if w > 0 and (h / float(w)) >= 1.05:
            return _file_to_data_uri(path), 1350
        # Bottom-strip gradient -> make sure it's tall enough to cover 4-line headlines
        return _file_to_data_uri(path), max(default_height, 850)
    except Exception:
        return _file_to_data_uri(path), max(default_height, 850)


def _sanitize_photo_source(photo_source: Optional[str]) -> str:
    """Accept a safe http(s) URL or local file path and return a CSS-safe URI."""
    if not photo_source:
        return ""
    candidate = photo_source.strip()
    local_path = Path(candidate)
    if local_path.exists() and local_path.is_file():
        return _file_to_data_uri(local_path) or ""

    parsed = urlparse(candidate)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return candidate.replace('"', "%22").replace("'", "%27").replace(")", "%29")
    return ""


def _resolve_colors(
    cfg: dict,
    category: str,
    preset: Optional[str] = None,
    base_color: Optional[str] = None,
    highlight_color: Optional[str] = None,
) -> tuple[str, str]:
    presets = cfg["color_presets"]
    chosen_key = preset or settings.CATEGORY_DEFAULT_PRESET.get(category, "default")
    chosen = presets.get(chosen_key, presets["default"])
    return (
        base_color or chosen["base"],
        highlight_color or chosen["highlight"],
    )


def render_news_card(
    headline_markup: str,
    output_path: Path,
    photo_source: Optional[str] = None,
    category: str = settings.DEFAULT_CATEGORY,
    color_preset: Optional[str] = None,
    base_color: Optional[str] = None,
    highlight_color: Optional[str] = None,
    object_pos_x: Optional[int] = None,
    object_pos_y: Optional[int] = None,
    browser: Optional[Browser] = None,
) -> Path:
    """
    Render a Voice of Justice news card at 2x Retina supersampling and downsample
    cleanly to an exact 1080x1350 PNG.
    """
    cfg = settings.load_layout_config()
    canvas = cfg["canvas"]
    photo_cfg = cfg["photo"]
    logo_cfg = cfg["logo"]
    tag_cfg = cfg["tag"]
    grad_cfg = cfg["gradient"]
    hl_cfg = cfg["headline"]

    en_font_uri = _file_to_data_uri(settings.BASE_DIR / hl_cfg["fonts"]["english"]["file"])
    if not en_font_uri:
        raise FileNotFoundError(
            "Missing required font in assets/fonts/ (Montserrat-Bold.ttf)."
        )

    logo_uri = _trimmed_png_data_uri(settings.BASE_DIR / logo_cfg["file"])
    tag_uri = _trimmed_png_data_uri(settings.get_tag_path(category))
    gradient_uri, gradient_height = _inspect_gradient(
        settings.BASE_DIR / grad_cfg["file"], grad_cfg["height"]
    )
    photo_uri = _sanitize_photo_source(photo_source)

    base_hex, hl_hex = _resolve_colors(cfg, category, color_preset, base_color, highlight_color)
    pos_x = object_pos_x if object_pos_x is not None else photo_cfg["default_object_position_x"]
    pos_y = object_pos_y if object_pos_y is not None else photo_cfg["default_object_position_y"]

    headline_html = build_unicode_headline_html(headline_markup)

    tag_label = html.escape(category.replace("_", " ").upper())
    tag_block = (
        f'<img class="tag-img" src="{tag_uri}" alt="{tag_label}" />'
        if tag_uri
        else f'<div class="tag-fallback">{tag_label}</div>'
    )
    logo_block = (
        f'<img class="logo-img" src="{logo_uri}" alt="Logo" />'
        if logo_uri
        else ""
    )
    gradient_block = (
        f'<img class="gradient-img" src="{gradient_uri}" alt="" />'
        if gradient_uri
        else '<div class="gradient-fallback"></div>'
    )
    photo_block = (
        f'<img class="bg-photo" src="{photo_uri}" alt="" />'
        if photo_uri
        else '<div class="bg-fallback"></div>'
    )

    en_scale = hl_cfg["fonts"]["english"]["size_scale"]
    en_offset = hl_cfg["fonts"]["english"]["baseline_offset_px"]

    page_html = f"""<!DOCTYPE html>
<html lang="si">
<head>
<meta charset="UTF-8" />
<link href="https://fonts.googleapis.com/css2?family=Noto+Sans+Sinhala:wght@700;800&display=swap" rel="stylesheet">
<style>
  @font-face {{
    font-family: 'MontserratBold';
    src: url('{en_font_uri}') format('truetype');
    font-weight: 700;
    font-style: normal;
  }}

  * {{
    box-sizing: border-box;
    margin: 0;
    padding: 0;
  }}

  html, body {{
    width: {canvas['width']}px;
    height: {canvas['height']}px;
    overflow: hidden;
    background: #0b1324;
  }}

  .card {{
    position: relative;
    width: {canvas['width']}px;
    height: {canvas['height']}px;
    overflow: hidden;
    background: #0b1324;
  }}

  .bg-photo {{
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    object-fit: cover;
    object-position: {pos_x}% {pos_y}%;
    z-index: 1;
  }}

  .bg-fallback {{
    position: absolute;
    inset: 0;
    background: radial-gradient(circle at 50% 30%, #263859 0%, #0b1324 80%);
    z-index: 1;
  }}

  .gradient-img {{
    position: absolute;
    left: 0;
    bottom: 0;
    width: 100%;
    height: {gradient_height}px;
    object-fit: fill;
    opacity: {grad_cfg['default_opacity']};
    z-index: 2;
  }}

  .gradient-fallback {{
    position: absolute;
    left: 0;
    bottom: 0;
    width: 100%;
    height: {gradient_height}px;
    background: {grad_cfg['fallback_css']};
    opacity: {grad_cfg['default_opacity']};
    z-index: 2;
  }}

  .logo-img {{
    position: absolute;
    left: {logo_cfg['x']}px;
    top: {logo_cfg['y']}px;
    width: {logo_cfg['width']}px;
    height: {logo_cfg['height']}px;
    object-fit: contain;
    z-index: 4;
  }}

  .tag-img {{
    position: absolute;
    right: {tag_cfg['right']}px;
    top: {tag_cfg['top']}px;
    height: {tag_cfg['height']}px;
    max-width: {tag_cfg['max_width']}px;
    object-fit: contain;
    z-index: 4;
  }}

  .tag-fallback {{
    position: absolute;
    right: {tag_cfg['right']}px;
    top: {tag_cfg['top']}px;
    height: {tag_cfg['height']}px;
    padding: 0 28px;
    border-radius: 999px;
    background: #0f2347;
    color: #FFD400;
    font-family: 'MontserratBold', sans-serif;
    font-size: 30px;
    letter-spacing: 1px;
    display: flex;
    align-items: center;
    justify-content: center;
    z-index: 4;
  }}

  .headline-wrap {{
    position: absolute;
    left: {hl_cfg['margin_x']}px;
    right: {hl_cfg['margin_x']}px;
    bottom: {hl_cfg['margin_bottom']}px;
    max-width: {hl_cfg['max_width']}px;
    margin: 0 auto;
    text-align: {hl_cfg['align']};
    z-index: 5;
  }}

  #headline {{
    font-size: {hl_cfg['base_font_size']}px;
    line-height: {hl_cfg['line_height']};
    color: {base_hex};
    text-shadow: {hl_cfg['text_shadow']};
    word-wrap: break-word;
    overflow-wrap: break-word;
  }}

  #headline .si {{
    font-family: 'Noto Sans Sinhala', sans-serif;
    font-weight: 800;
  }}

  #headline .en {{
    font-family: 'MontserratBold', sans-serif;
    font-size: {en_scale}em;
    position: relative;
    top: {en_offset}px;
  }}

  #headline .hl {{
    color: {hl_hex};
  }}
</style>
</head>
<body>
  <div class="card">
    {photo_block}
    {gradient_block}
    {logo_block}
    {tag_block}
    <div class="headline-wrap">
      <div id="headline">{headline_html}</div>
    </div>
  </div>
  <script>
    (function fitHeadline() {{
      const el = document.getElementById('headline');
      const maxH = {hl_cfg['max_height']};
      const minSize = {hl_cfg['min_font_size']};
      let size = {hl_cfg['base_font_size']};
      while (el.scrollHeight > maxH && size > minSize) {{
        size -= 2;
        el.style.fontSize = size + 'px';
      }}
    }})();
  </script>
</body>
</html>
"""

    output_path.parent.mkdir(parents=True, exist_ok=True)

    with ExitStack() as stack:
        if browser is None:
            p = stack.enter_context(sync_playwright())
            browser = p.chromium.launch()
            stack.callback(browser.close)

        page = browser.new_page(
            viewport={"width": canvas["width"], "height": canvas["height"]},
            device_scale_factor=canvas["device_scale_factor"],
        )
        stack.callback(page.close)
        page.set_content(page_html, wait_until="networkidle")
        page.evaluate("document.fonts.ready")
        raw_png = page.screenshot(type="png")

    # Downsample 2x Retina render cleanly to exact 1080x1350 pixels
    with Image.open(io.BytesIO(raw_png)) as img:
        if img.size != (canvas["width"], canvas["height"]):
            img = img.resize((canvas["width"], canvas["height"]), Image.Resampling.LANCZOS)
        img.save(output_path, format="PNG", optimize=True)

    return output_path