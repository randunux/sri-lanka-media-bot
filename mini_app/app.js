const WORKER_BASE = "https://sri-lanka-media-bot.randunuyasarathna123.workers.dev";
const W = 1080;
const H = 1350;

const canvas = document.getElementById("cardCanvas");
const ctx = canvas.getContext("2d");
const statusEl = document.getElementById("status");
const photoStrip = document.getElementById("photoStrip");
const fileInput = document.getElementById("fileInput");
const headlineInput = document.getElementById("headlineInput");
const categorySelect = document.getElementById("categorySelect");
const zoomRange = document.getElementById("zoomRange");
const zoomVal = document.getElementById("zoomVal");
const fontRange = document.getElementById("fontRange");
const fontVal = document.getElementById("fontVal");
const downloadBtn = document.getElementById("downloadBtn");
const canvasWrap = document.getElementById("canvasWrap");
const searchInput = document.getElementById("searchInput");
const searchBtn = document.getElementById("searchBtn");
const searchStrip = document.getElementById("searchStrip");
const captionInput = document.getElementById("captionInput");
const saveBtn = document.getElementById("saveBtn");
const copyCaptionBtn = document.getElementById("copyCaptionBtn");
const pasteCaptionBtn = document.getElementById("pasteCaptionBtn");

const state = {
  photoImg: null,
  logoImg: null,
  gradientImg: null,
  tagImg: null,
  zoom: 1.0,
  offsetX: 0,
  offsetY: 0,
  headline: "ශ්‍රී ලංකාවේ **නව ආර්ථික** තීරණය අද ප්‍රකාශයට",
  category: "local_news",
  baseColor: "#FFFFFF",
  highlightColor: "#FFD400",
  fontSize: 82,
  draftId: "custom",
};

function setStatus(msg) {
  statusEl.textContent = msg;
}

function loadImage(src, useCors = true) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    if (useCors) img.crossOrigin = "anonymous";
    img.onload = () => resolve(img);
    img.onerror = (e) => reject(e);
    img.src = src;
  });
}

// Auto-trim transparent padding around logo & tag PNGs (mirrors Python renderer)
function trimTransparentImage(img) {
  const tmp = document.createElement("canvas");
  tmp.width = img.width;
  tmp.height = img.height;
  const tctx = tmp.getContext("2d");
  tctx.drawImage(img, 0, 0);
  const { data, width, height } = tctx.getImageData(0, 0, tmp.width, tmp.height);

  let minX = width, minY = height, maxX = 0, maxY = 0, found = false;
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      if (data[(y * width + x) * 4 + 3] > 5) {
        if (x < minX) minX = x;
        if (x > maxX) maxX = x;
        if (y < minY) minY = y;
        if (y > maxY) maxY = y;
        found = true;
      }
    }
  }
  if (!found) return img;

  const cw = maxX - minX + 1;
  const ch = maxY - minY + 1;
  const cropped = document.createElement("canvas");
  cropped.width = cw;
  cropped.height = ch;
  cropped.getContext("2d").drawImage(tmp, minX, minY, cw, ch, 0, 0, cw, ch);
  return cropped;
}

function proxiedUrl(url) {
  if (!url || url.startsWith("data:") || url.startsWith("blob:") || url.startsWith("./")) {
    return url;
  }
  return `${WORKER_BASE}/proxy?url=${encodeURIComponent(url)}`;
}

async function loadCategoryTag(category) {
  try {
    const img = await loadImage(`./assets/branding/tags/${category}.png`, false);
    state.tagImg = trimTransparentImage(img);
  } catch {
    state.tagImg = null;
  }
  render();
}

async function setPhotoFromUrl(url) {
  setStatus("Loading photo...");
  try {
    state.photoImg = await loadImage(proxiedUrl(url), true);
    state.zoom = 1.0;
    state.offsetX = 0;
    state.offsetY = 0;
    zoomRange.value = 100;
    zoomVal.textContent = "100%";
    setStatus("Ready");
    render();
  } catch {
    setStatus("Photo blocked — try another or upload");
  }
}

function addCandidateThumbs(urls) {
  // Remove old thumbs (keep upload button)
  photoStrip.querySelectorAll(".thumb").forEach((el) => el.remove());

  urls.forEach((url, idx) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "thumb" + (idx === 0 ? " active" : "");
    const img = document.createElement("img");
    img.src = proxiedUrl(url);
    btn.appendChild(img);

    btn.addEventListener("click", () => {
      photoStrip.querySelectorAll(".thumb").forEach((t) => t.classList.remove("active"));
      btn.classList.add("active");
      setPhotoFromUrl(url);
    });
    photoStrip.insertBefore(btn, photoStrip.lastElementChild);
  });
}

async function runPhotoSearch() {
  const q = (searchInput.value || "").trim();
  if (q.length < 2) return;

  searchBtn.disabled = true;
  searchBtn.textContent = "...";
  setStatus(`Searching "${q}"...`);

  try {
    const resp = await fetch(`${WORKER_BASE}/search?q=${encodeURIComponent(q)}`);
    if (!resp.ok) throw new Error("Search failed");
    const data = await resp.json();
    const items = data.results || [];

    searchStrip.innerHTML = "";
    if (items.length === 0) {
      searchStrip.classList.remove("visible");
      setStatus("No photos found — try simpler English keywords");
      return;
    }

    items.forEach((item) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "thumb";
      btn.title = item.source;
      const img = document.createElement("img");
      img.src = proxiedUrl(item.thumb);
      img.loading = "lazy";
      btn.appendChild(img);

      btn.addEventListener("click", () => {
        document.querySelectorAll(".thumb").forEach((t) => t.classList.remove("active"));
        btn.classList.add("active");
        setPhotoFromUrl(item.full);
      });
      searchStrip.appendChild(btn);
    });

    searchStrip.classList.add("visible");
    setStatus(`Found ${items.length} photos — tap one`);
  } catch {
    setStatus("Search error — check Worker deployment");
  } finally {
    searchBtn.disabled = false;
    searchBtn.textContent = "Search";
  }
}

function drawCoverPhoto() {
  const img = state.photoImg;
  if (!img) {
    const grad = ctx.createRadialGradient(W / 2, H * 0.3, 40, W / 2, H * 0.3, 900);
    grad.addColorStop(0, "#263859");
    grad.addColorStop(1, "#0b1324");
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, W, H);
    return;
  }

  const baseScale = Math.max(W / img.width, H / img.height);
  const scale = baseScale * state.zoom;
  const dw = img.width * scale;
  const dh = img.height * scale;

  // Clamp pan so no black edges show
  const maxX = Math.max(0, (dw - W) / 2);
  const maxY = Math.max(0, (dh - H) / 2);
  state.offsetX = Math.max(-maxX, Math.min(maxX, state.offsetX));
  state.offsetY = Math.max(-maxY, Math.min(maxY, state.offsetY));

  const dx = (W - dw) / 2 + state.offsetX;
  const dy = (H - dh) / 2 + state.offsetY;
  ctx.drawImage(img, dx, dy, dw, dh);
}

function drawGradient() {
  if (state.gradientImg) {
    const gw = state.gradientImg.width;
    const gh = state.gradientImg.height;
    const drawH = gw > 0 && gh / gw >= 1.05 ? H : 850;
    ctx.drawImage(state.gradientImg, 0, H - drawH, W, drawH);
  } else {
    const g = ctx.createLinearGradient(0, H - 850, 0, H);
    g.addColorStop(0, "rgba(0,0,0,0)");
    g.addColorStop(0.5, "rgba(0,0,0,0.68)");
    g.addColorStop(1, "rgba(0,0,0,0.96)");
    ctx.fillStyle = g;
    ctx.fillRect(0, H - 850, W, 850);
  }
}

function drawLogoAndTag() {
  if (state.logoImg) {
    const maxW = 140;
    const maxH = 140;
    const ratio = Math.min(maxW / state.logoImg.width, maxH / state.logoImg.height);
    ctx.drawImage(state.logoImg, 48, 44, state.logoImg.width * ratio, state.logoImg.height * ratio);
  }

  if (state.tagImg) {
    const targetH = 74;
    const ratio = Math.min(340 / state.tagImg.width, targetH / state.tagImg.height);
    const tw = state.tagImg.width * ratio;
    const th = state.tagImg.height * ratio;
    ctx.drawImage(state.tagImg, W - 48 - tw, 52, tw, th);
  } else {
    const label = state.category.replace(/_/g, " ").toUpperCase();
    ctx.save();
    ctx.font = '700 28px "MontserratBold", sans-serif';
    const textW = ctx.measureText(label).width;
    const pillW = textW + 56;
    const pillH = 68;
    const px = W - 48 - pillW;
    const py = 54;
    ctx.fillStyle = "#0f2347";
    ctx.beginPath();
    ctx.roundRect(px, py, pillW, pillH, 999);
    ctx.fill();
    ctx.fillStyle = "#FFD400";
    ctx.textBaseline = "middle";
    ctx.fillText(label, px + 28, py + pillH / 2 + 2);
    ctx.restore();
  }
}

function isSinhalaText(str) {
  return /[\u0D80-\u0DFF]/.test(str);
}

function tokenizeHeadline(markup) {
  const tokens = [];
  const parts = String(markup || "").split(/(\*\*.*?\*\*)/g);

  for (const part of parts) {
    if (!part) continue;
    const isHighlight = part.startsWith("**") && part.endsWith("**") && part.length > 4;
    const clean = isHighlight ? part.slice(2, -2) : part;

    const words = clean.split(/(\s+)/);
    for (const word of words) {
      if (!word) continue;
      if (/^\s+$/.test(word)) {
        tokens.push({ text: " ", script: "en", highlight: isHighlight, isSpace: true });
        continue;
      }
      tokens.push({
        text: word,
        script: isSinhalaText(word) ? "si" : "en",
        highlight: isHighlight,
        isSpace: false,
      });
    }
  }
  return tokens;
}

function setTokenFont(tok, baseSize) {
  if (tok.script === "si") {
    ctx.font = `800 ${Math.round(baseSize * 0.88)}px "Noto Sans Sinhala", sans-serif`;
  } else {
    ctx.font = `700 ${Math.round(baseSize * 0.84)}px "MontserratBold", sans-serif`;
  }
}

function drawHeadline() {
  const tokens = tokenizeHeadline(state.headline);
  const maxWidth = W - 128;
  const baseSize = state.fontSize;
  const lineHeight = baseSize * 1.28;

  const lines = [];
  let currentLine = [];
  let currentWidth = 0;

  for (const tok of tokens) {
    setTokenFont(tok, baseSize);
    const w = ctx.measureText(tok.text).width;

    if (currentWidth + w > maxWidth && currentLine.length > 0 && !tok.isSpace) {
      lines.push(currentLine);
      currentLine = [tok];
      currentWidth = w;
    } else {
      if (currentLine.length === 0 && tok.isSpace) continue;
      currentLine.push(tok);
      currentWidth += w;
    }
  }
  if (currentLine.length > 0) lines.push(currentLine);

  const bottomMargin = 72;
  const totalHeight = lines.length * lineHeight;
  let y = H - bottomMargin - totalHeight + baseSize * 0.9;

  ctx.save();
  ctx.shadowColor = "rgba(0, 0, 0, 0.72)";
  ctx.shadowBlur = 18;
  ctx.shadowOffsetY = 4;
  ctx.textBaseline = "alphabetic";

  for (const line of lines) {
    let lineW = 0;
    for (const tok of line) {
      setTokenFont(tok, baseSize);
      lineW += ctx.measureText(tok.text).width;
    }

    let x = (W - lineW) / 2;
    for (const tok of line) {
      setTokenFont(tok, baseSize);
      ctx.fillStyle = tok.highlight ? state.highlightColor : state.baseColor;
      ctx.fillText(tok.text, x, y);
      x += ctx.measureText(tok.text).width;
    }
    y += lineHeight;
  }
  ctx.restore();
}

function render() {
  ctx.clearRect(0, 0, W, H);
  drawCoverPhoto();
  drawGradient();
  drawLogoAndTag();
  drawHeadline();
}

// Drag-to-pan on canvas (touch + mouse)
let dragging = false;
let lastX = 0;
let lastY = 0;

canvasWrap.addEventListener("pointerdown", (e) => {
  dragging = true;
  lastX = e.clientX;
  lastY = e.clientY;
  canvasWrap.setPointerCapture(e.pointerId);
});

canvasWrap.addEventListener("pointermove", (e) => {
  if (!dragging || !state.photoImg) return;
  const rect = canvasWrap.getBoundingClientRect();
  const scaleFactor = W / rect.width;
  state.offsetX += (e.clientX - lastX) * scaleFactor;
  state.offsetY += (e.clientY - lastY) * scaleFactor;
  lastX = e.clientX;
  lastY = e.clientY;
  render();
});

canvasWrap.addEventListener("pointerup", () => { dragging = false; });
canvasWrap.addEventListener("pointercancel", () => { dragging = false; });

// UI Control Listeners
zoomRange.addEventListener("input", () => {
  state.zoom = Number(zoomRange.value) / 100;
  zoomVal.textContent = `${zoomRange.value}%`;
  render();
});

fontRange.addEventListener("input", () => {
  state.fontSize = Number(fontRange.value);
  fontVal.textContent = `${state.fontSize}px`;
  render();
});

headlineInput.addEventListener("input", () => {
  state.headline = headlineInput.value;
  render();
});

categorySelect.addEventListener("change", () => {
  state.category = categorySelect.value;
  loadCategoryTag(state.category);
});

document.querySelectorAll(".swatch").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".swatch").forEach((s) => s.classList.remove("active"));
    btn.classList.add("active");
    state.highlightColor = btn.dataset.color;
    render();
  });
});

fileInput.addEventListener("change", (e) => {
  const file = e.target.files?.[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => setPhotoFromUrl(reader.result);
  reader.readAsDataURL(file);
});

searchBtn.addEventListener("click", runPhotoSearch);
searchInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter") {
    e.preventDefault();
    runPhotoSearch();
  }
});

downloadBtn.addEventListener("click", () => {
  const link = document.createElement("a");
  link.download = `voj_card_${state.draftId}.png`;
  link.href = canvas.toDataURL("image/png");
  link.click();
});

// Bootstrap app
async function init() {
  if (window.Telegram?.WebApp) {
    window.Telegram.WebApp.ready();
    window.Telegram.WebApp.expand();
  }

  await document.fonts.ready;

  // Load static branding
  try { state.logoImg = trimTransparentImage(await loadImage("./assets/branding/logo.png", false)); } catch {}
  try { state.gradientImg = await loadImage("./assets/branding/gradient.png", false); } catch {}

  const params = new URLSearchParams(window.location.search);
  const draftId = params.get("draft");

  if (draftId) {
    state.draftId = draftId;
    setStatus(`Loading draft ${draftId}...`);
    try {
      const resp = await fetch(`${WORKER_BASE}/draft?id=${encodeURIComponent(draftId)}`);
      if (resp.ok) {
        const draft = await resp.json();
        state.headline = draft.card_headline || state.headline;
        state.category = draft.category || "local_news";
        headlineInput.value = state.headline;
        categorySelect.value = state.category;
        captionInput.value = draft.caption || draft.facebook_post || "";
        await loadCategoryTag(state.category);

        const candidates = draft.photo_candidates || [];
        addCandidateThumbs(candidates);
        if (candidates.length > 0) {
          await setPhotoFromUrl(candidates[0]);
        } else {
          setStatus("No auto-photo — upload one");
          render();
        }
        return;
      }
      const errData = await resp.json().catch(() => ({}));
      setStatus(errData.error || `Draft error (HTTP ${resp.status})`);
    } catch (err) {
      setStatus(`Network error: ${err.message}`);
    }
  }

  headlineInput.value = state.headline;
  await loadCategoryTag(state.category);
  render();
}

saveBtn.addEventListener("click", async () => {
  if (!state.draftId || state.draftId === "custom") {
    setStatus("Open this editor from a Telegram draft to update it.");
    return;
  }

  saveBtn.disabled = true;
  saveBtn.textContent = "⏳ Updating Telegram card...";
  setStatus("Uploading updated card...");

  try {
    const blob = await new Promise((resolve) =>
      canvas.toBlob(resolve, "image/jpeg", 0.92)
    );
    const form = new FormData();
    form.append("draft_id", state.draftId);
    form.append("card_headline", headlineInput.value.trim());
    form.append("category", categorySelect.value);
    form.append("caption", captionInput.value.trim());
    form.append("image", blob, `voj_${state.draftId}.jpg`);

    const resp = await fetch(`${WORKER_BASE}/update-card`, {
      method: "POST",
      body: form,
    });
    const result = await resp.json();
    if (!resp.ok || !result.ok) {
      throw new Error(result.error || `HTTP ${resp.status}`);
    }

    setStatus("✅ Updated in Telegram!");
    saveBtn.textContent = "✅ Updated! Return to Telegram";
    setTimeout(() => {
      saveBtn.textContent = "💾 Save & Update Card in Telegram";
    }, 3000);
  } catch (err) {
    setStatus(`⚠️ Update failed: ${err.message}`);
    saveBtn.textContent = "💾 Save & Update Card in Telegram";
  } finally {
    saveBtn.disabled = false;
  }
});

copyCaptionBtn.addEventListener("click", async () => {
  const text = captionInput.value || "";
  if (!text.trim()) {
    setStatus("Nothing to copy");
    return;
  }
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    // Fallback for restricted mobile WebViews
    captionInput.select();
    document.execCommand("copy");
  }
  copyCaptionBtn.textContent = "✅ Copied";
  setStatus("Caption copied to clipboard");
  setTimeout(() => { copyCaptionBtn.textContent = "📋 Copy"; }, 1800);
});

pasteCaptionBtn.addEventListener("click", async () => {
  try {
    const clipText = await navigator.clipboard.readText();
    if (!clipText) {
      setStatus("Clipboard is empty");
      return;
    }
    captionInput.value = clipText;
    pasteCaptionBtn.textContent = "✅ Pasted";
    setStatus("Caption replaced from clipboard");
    setTimeout(() => { pasteCaptionBtn.textContent = "📥 Paste"; }, 1800);
  } catch {
    setStatus("Clipboard blocked by browser — long-press inside the box to paste");
  }
});

init();