const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
};

function jsonResponse(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json", ...CORS_HEADERS },
  });
}

function isBlockedHost(hostname) {
  const h = hostname.toLowerCase();
  return (
    h === "localhost" ||
    h.endsWith(".local") ||
    h.startsWith("127.") ||
    h.startsWith("10.") ||
    h.startsWith("192.168.") ||
    h.startsWith("169.254.") ||
    h === "::1"
  );
}

async function answerTelegramCallback(token, callbackQueryId, text, showAlert = false) {
  await fetch(`https://api.telegram.org/bot${token}/answerCallbackQuery`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      callback_query_id: callbackQueryId,
      text,
      show_alert: showAlert,
    }),
  });
}

async function sendTelegramMessage(token, chatId, text) {
  await fetch(`https://api.telegram.org/bot${token}/sendMessage`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      chat_id: chatId,
      text,
      parse_mode: "HTML",
      disable_web_page_preview: true,
    }),
  });
}

async function handleStatusCommand(chatId, env) {
  // Optional lock: if ADMIN_CHAT_ID is set in Cloudflare, only respond to that chat
  if (env.ADMIN_CHAT_ID && String(chatId) !== String(env.ADMIN_CHAT_ID)) {
    return jsonResponse({ ok: true, ignored: "unauthorized_chat" });
  }

  const slNow = new Date(Date.now() + 330 * 60 * 1000);
  const todayStr = slNow.toISOString().slice(0, 10);
  const monthStart = `${todayStr.slice(0, 7)}-01`;

  const ghHeaders = {
    Authorization: `Bearer ${env.GITHUB_TOKEN}`,
    Accept: "application/vnd.github+json",
    "User-Agent": "SriLankaMediaBot-Worker/1.0",
    "Cache-Control": "no-cache",
  };

  // 1. Gemini daily calls from data/api_usage.json
  const geminiTask = (async () => {
    const url = `https://api.github.com/repos/${env.GITHUB_OWNER}/${env.GITHUB_REPO}/contents/data/api_usage.json?ref=main`;
    const resp = await fetch(url, {
      headers: { ...ghHeaders, Accept: "application/vnd.github.raw+json" },
      cf: { cacheTtl: 0, cacheEverything: false },
    });
    if (!resp.ok) return "⚠️ Could not read data/api_usage.json";
    const usage = await resp.json();
    if (usage.date !== todayStr) {
      return `0 / 150 calls today (${todayStr})`;
    }
    const calls = usage.calls || 0;
    const byModel = usage.by_model || {};
    const breakdown = Object.entries(byModel)
      .map(([m, c]) => `  • ${m}: ${c}`)
      .join("\n");
    return `${calls} / 150 calls today${breakdown ? "\n" + breakdown : ""}`;
  })();

  // 2. GitHub Actions monthly minutes (from this month's workflow runs)
  const actionsTask = (async () => {
    const url =
      `https://api.github.com/repos/${env.GITHUB_OWNER}/${env.GITHUB_REPO}` +
      `/actions/runs?created=>=${monthStart}&per_page=100`;
    const resp = await fetch(url, { headers: ghHeaders });
    if (!resp.ok) return `⚠️ GitHub API HTTP ${resp.status}`;
    const data = await resp.json();
    const totalRuns = data.total_count || 0;
    const completed = (data.workflow_runs || []).filter(
      (r) => r.status === "completed" && r.run_started_at && r.updated_at
    );

    let sampleMins = 0;
    for (const run of completed) {
      const ms = new Date(run.updated_at) - new Date(run.run_started_at);
      // GitHub bills every job rounded up to a whole minute
      sampleMins += Math.max(1, Math.ceil(Math.max(ms, 1000) / 60000));
    }

    let estMins = sampleMins;
    let approx = "";
    if (totalRuns > completed.length && completed.length > 0) {
      estMins = Math.round((sampleMins / completed.length) * totalRuns);
      approx = "~";
    }
    const remaining = Math.max(0, 2000 - estMins);
    return `${approx}${estMins} / 2,000 min used (${approx}${remaining} min left)\n  • Runs this month: ${totalRuns}`;
  })();

  // 3. Pixabay live rate limit headers (100 req/60s)
  const pixabayTask = (async () => {
    if (!env.PIXABAY_API_KEY) return "Not configured in Worker";
    const resp = await fetch(
      `https://pixabay.com/api/?key=${encodeURIComponent(env.PIXABAY_API_KEY)}&q=sri+lanka&per_page=3`
    );
    const limit = resp.headers.get("X-RateLimit-Limit") || "100";
    const remaining = resp.headers.get("X-RateLimit-Remaining");
    if (remaining !== null) {
      return `${remaining} / ${limit} requests left (60s window)`;
    }
    return `HTTP ${resp.status}`;
  })();

  // 4. Serper.dev (Google Images) — zero-credit config check (no balance API)
  const serperLine = env.SERPER_API_KEY
    ? "Active (2,500 free queries — check serper.dev dashboard)"
    : "Not configured in Worker";

  const [gRes, aRes, pRes] = await Promise.allSettled([
    geminiTask,
    actionsTask,
    pixabayTask,
  ]);

  const geminiLine = gRes.status === "fulfilled" ? gRes.value : "⚠️ Error";
  const actionsLine = aRes.status === "fulfilled" ? aRes.value : "⚠️ Error";
  const pixabayLine = pRes.status === "fulfilled" ? pRes.value : "⚠️ Error";

  const slTime = slNow.toISOString().replace("T", " ").slice(0, 16) + " SLST";
  const report = [
    `📊 <b>System Status & Credits</b>`,
    `🕒 ${slTime}`,
    ``,
    `🤖 <b>Gemini API (Daily Cap)</b>`,
    geminiLine,
    ``,
    `⚙️ <b>GitHub Actions (Monthly Free Tier)</b>`,
    actionsLine,
    ``,
    `🖼 <b>Pixabay API (Auto Fallback)</b>`,
    pixabayLine,
    ``,
    `🔎 <b>Serper.dev (Mini App Google Images)</b>`,
    serperLine,
    ``,
    `☁️ <b>Cloudflare Worker:</b> Active (100k req/day free)`,
  ].join("\n");

  await sendTelegramMessage(env.TELEGRAM_BOT_TOKEN, chatId, report);
  return jsonResponse({ ok: true, command: "status" });
}

async function triggerAththaWorkflow(env, draftId) {
  const url = `https://api.github.com/repos/${env.GITHUB_OWNER}/${env.GITHUB_REPO}/dispatches`;
  return fetch(url, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.GITHUB_TOKEN}`,
      Accept: "application/vnd.github+json",
      "User-Agent": "SriLankaMediaBot-Worker/1.0",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      event_type: "generate_aththa",
      client_payload: { draft_id: draftId },
    }),
  });
}

function utf8ToBase64(str) {
  const bytes = new TextEncoder().encode(str);
  let binary = "";
  for (let i = 0; i < bytes.length; i++) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary);
}

function base64ToUtf8(b64) {
  const binary = atob(b64.replace(/\s+/g, ""));
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i);
  }
  return new TextDecoder().decode(bytes);
}

async function ghReadFile(env, path) {
  const url = `https://api.github.com/repos/${env.GITHUB_OWNER}/${env.GITHUB_REPO}/contents/${path}?ref=main`;
  const resp = await fetch(url, {
    headers: {
      Authorization: `Bearer ${env.GITHUB_TOKEN}`,
      Accept: "application/vnd.github+json",
      "User-Agent": "SriLankaMediaBot-Worker/1.0",
      "Cache-Control": "no-cache",
    },
    cf: { cacheTtl: 0, cacheEverything: false },
  });
  if (resp.status === 404) return { exists: false, sha: null, text: "" };
  if (!resp.ok) throw new Error(`GitHub read ${path} failed: HTTP ${resp.status}`);
  const data = await resp.json();
  return {
    exists: true,
    sha: data.sha,
    text: data.content ? base64ToUtf8(data.content) : "",
  };
}

async function ghWriteFile(env, path, text, message, sha = null) {
  const url = `https://api.github.com/repos/${env.GITHUB_OWNER}/${env.GITHUB_REPO}/contents/${path}`;
  const body = {
    message,
    content: utf8ToBase64(text),
    branch: "main",
  };
  if (sha) body.sha = sha;

  const resp = await fetch(url, {
    method: "PUT",
    headers: {
      Authorization: `Bearer ${env.GITHUB_TOKEN}`,
      Accept: "application/vnd.github+json",
      "User-Agent": "SriLankaMediaBot-Worker/1.0",
      "Content-Type": "application/json",
    },
    body: JSON.stringify(body),
  });
  if (!resp.ok) {
    throw new Error(`GitHub write ${path} failed: HTTP ${resp.status}`);
  }
}

async function handleFeedbackCallback(kind, draftId, cbId, env) {
  try {
    const draftsFile = await ghReadFile(env, "data/pending_drafts.json");
    const store = draftsFile.exists ? JSON.parse(draftsFile.text) : { drafts: {} };
    const draft = store?.drafts?.[draftId];
    if (!draft) {
      await answerTelegramCallback(env.TELEGRAM_BOT_TOKEN, cbId, "Draft not found in history.", true);
      return jsonResponse({ ok: false, error: "draft_not_found" });
    }

    const fbFile = await ghReadFile(env, "data/feedback.json");
    const fb = fbFile.exists ? JSON.parse(fbFile.text) : { golden: [], rejected: [] };
    fb.golden = Array.isArray(fb.golden) ? fb.golden : [];
    fb.rejected = Array.isArray(fb.rejected) ? fb.rejected : [];

    const now = new Date().toISOString();
    fb.golden = fb.golden.filter((x) => x.draft_id !== draftId);
    fb.rejected = fb.rejected.filter((x) => x.draft_id !== draftId);

    if (kind === "good") {
      fb.golden.push({
        draft_id: draftId,
        category: draft.category || "local_news",
        source_name: draft.source_name || "",
        title: draft.title || "",
        card_headline: draft.card_headline || "",
        facebook_post: draft.facebook_post || "",
        saved_at: now,
      });
      fb.golden = fb.golden.slice(-60);
    } else {
      fb.rejected.push({
        draft_id: draftId,
        category: draft.category || "local_news",
        source_name: draft.source_name || "",
        title: draft.title || "",
        saved_at: now,
      });
      fb.rejected = fb.rejected.slice(-60);
    }

    await ghWriteFile(
      env,
      "data/feedback.json",
      JSON.stringify(fb, null, 2) + "\n",
      `chore(feedback): log ${kind} draft ${draftId} [skip ci]`,
      fbFile.sha
    );

    const toast =
      kind === "good"
        ? "⭐ Saved as Golden Example! Bot will mirror this style."
        : "👎 Logged! Bot will avoid similar stories.";
    await answerTelegramCallback(env.TELEGRAM_BOT_TOKEN, cbId, toast);
    return jsonResponse({ ok: true, feedback: kind, draft_id: draftId });
  } catch (err) {
    console.error("Feedback save failed:", err);
    await answerTelegramCallback(env.TELEGRAM_BOT_TOKEN, cbId, "⚠️ Could not save feedback.", true);
    return jsonResponse({ ok: false, error: String(err) }, 500);
  }
}

async function handleRuleCommand(chatId, rawText, env) {
  if (env.ADMIN_CHAT_ID && String(chatId) !== String(env.ADMIN_CHAT_ID)) {
    return jsonResponse({ ok: true, ignored: "unauthorized_chat" });
  }

  const ruleText = rawText.replace(/^\/rule(?:@\S+)?\s*/i, "").trim();
  if (!ruleText) {
    await sendTelegramMessage(
      env.TELEGRAM_BOT_TOKEN,
      chatId,
      "Usage: <code>/rule Keep IMF and CBSL in English</code>"
    );
    return jsonResponse({ ok: true });
  }

  try {
    const file = await ghReadFile(env, "assets/style_samples/corrections.txt");
    const base = file.text.trim();
    const updated = (base ? `${base}\n- ${ruleText}\n` : `- ${ruleText}\n`);
    await ghWriteFile(
      env,
      "assets/style_samples/corrections.txt",
      updated,
      "chore(rules): add editorial correction via Telegram [skip ci]",
      file.sha
    );
    await sendTelegramMessage(
      env.TELEGRAM_BOT_TOKEN,
      chatId,
      `✅ <b>Rule saved to corrections.txt:</b>\n• ${ruleText}`
    );
    return jsonResponse({ ok: true, command: "rule" });
  } catch (err) {
    await sendTelegramMessage(env.TELEGRAM_BOT_TOKEN, chatId, `⚠️ Failed to save rule: ${err}`);
    return jsonResponse({ ok: false, error: String(err) }, 500);
  }
}

async function handleRunCommand(chatId, rawText, env) {
  if (env.ADMIN_CHAT_ID && String(chatId) !== String(env.ADMIN_CHAT_ID)) {
    return jsonResponse({ ok: true, ignored: "unauthorized_chat" });
  }

  // Optional: allow "/run 5" to override the default limit of 10
  const parts = rawText.trim().split(/\s+/);
  const customLimit = parts[1] && /^\d+$/.test(parts[1]) ? parts[1] : "10";

  const url = `https://api.github.com/repos/${env.GITHUB_OWNER}/${env.GITHUB_REPO}/actions/workflows/news_pipeline.yml/dispatches`;
  const resp = await fetch(url, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.GITHUB_TOKEN}`,
      Accept: "application/vnd.github+json",
      "User-Agent": "SriLankaMediaBot-Worker/1.0",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      ref: "main",
      inputs: {
        limit: customLimit,
        ignore_quiet_hours: "true",
      },
    }),
  });

  if (resp.ok) {
    await sendTelegramMessage(
      env.TELEGRAM_BOT_TOKEN,
      chatId,
      `🚀 <b>Pipeline triggered!</b>\nLimit: ${customLimit} | Quiet hours bypassed.\nFresh drafts will arrive in ~1–2 mins.`
    );
    return jsonResponse({ ok: true, command: "run", limit: customLimit });
  }

  const errText = await resp.text();
  console.error("Manual /run dispatch failed:", resp.status, errText);
  await sendTelegramMessage(
    env.TELEGRAM_BOT_TOKEN,
    chatId,
    `⚠️ Failed to trigger pipeline (HTTP ${resp.status}).`
  );
  return jsonResponse({ ok: false, status: resp.status });
}

async function handleTelegramWebhook(request, env) {
  const secretHeader = request.headers.get("X-Telegram-Bot-Api-Secret-Token") || "";
  if (!env.TELEGRAM_WEBHOOK_SECRET || secretHeader !== env.TELEGRAM_WEBHOOK_SECRET) {
    return new Response("Unauthorized", { status: 401 });
  }

  let update;
  try {
    update = await request.json();
  } catch {
    return new Response("Bad Request", { status: 400 });
  }

  // Handle /status or /credits commands (from direct bot DM or private channels)
  const msg = update.message || update.channel_post;
  if (msg && msg.text) {
    const cmd = msg.text.trim().split(/\s+/)[0].toLowerCase();
    if (cmd === "/status" || cmd === "/credits" || cmd.startsWith("/status@")) {
      return handleStatusCommand(msg.chat.id, env);
    }
    if (cmd === "/rule" || cmd.startsWith("/rule@")) {
      return handleRuleCommand(msg.chat.id, msg.text, env);
    }
    if (cmd === "/run" || cmd.startsWith("/run@")) {
      return handleRunCommand(msg.chat.id, msg.text, env);
    }
  }

  const cb = update.callback_query;
  if (!cb || !cb.data) {
    return jsonResponse({ ok: true, ignored: true });
  }

  const data = String(cb.data);
  if (data.startsWith("good:") || data.startsWith("bad:")) {
    const [kind, idPart] = data.split(":");
    const cleanId = (idPart || "").trim();
    if (!/^[a-f0-9]{6,16}$/i.test(cleanId)) {
      await answerTelegramCallback(env.TELEGRAM_BOT_TOKEN, cb.id, "Invalid draft ID.", true);
      return jsonResponse({ ok: false, error: "invalid_draft_id" });
    }
    return handleFeedbackCallback(kind, cleanId, cb.id, env);
  }

  if (!data.startsWith("ak:")) {
    await answerTelegramCallback(env.TELEGRAM_BOT_TOKEN, cb.id, "Unknown action.");
    return jsonResponse({ ok: true });
  }

  const draftId = data.slice(3).trim();
  if (!/^[a-f0-9]{6,16}$/i.test(draftId)) {
    await answerTelegramCallback(env.TELEGRAM_BOT_TOKEN, cb.id, "Invalid draft ID.", true);
    return jsonResponse({ ok: false, error: "invalid_draft_id" });
  }

  const ghResp = await triggerAththaWorkflow(env, draftId);
  if (ghResp.ok) {
    await answerTelegramCallback(
      env.TELEGRAM_BOT_TOKEN,
      cb.id,
      "✍️ Generating ඇත්ත කතා... Check your Aththa chat in ~30s!"
    );
    return jsonResponse({ ok: true, triggered: draftId });
  }

  const errText = await ghResp.text();
  console.error("GitHub dispatch failed:", ghResp.status, errText);
  await answerTelegramCallback(
    env.TELEGRAM_BOT_TOKEN,
    cb.id,
    `⚠️ Failed to trigger workflow (HTTP ${ghResp.status}).`,
    true
  );
  return jsonResponse({ ok: false, status: ghResp.status });
}

async function handleImageProxy(urlObj) {
  const target = urlObj.searchParams.get("url") || "";
  let parsed;
  try {
    parsed = new URL(target);
  } catch {
    return new Response("Invalid URL", { status: 400, headers: CORS_HEADERS });
  }

  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    return new Response("Unsupported protocol", { status: 400, headers: CORS_HEADERS });
  }
  if (isBlockedHost(parsed.hostname)) {
    return new Response("Blocked host", { status: 403, headers: CORS_HEADERS });
  }

  const isWiki =
    parsed.hostname.includes("wikimedia.org") || parsed.hostname.includes("wikipedia.org");
  const ua = isWiki
    ? "SriLankaMediaBot/1.0 (https://github.com/sri-lanka-media-bot)"
    : "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36";

  const upstream = await fetch(parsed.toString(), {
    headers: { "User-Agent": ua },
    redirect: "follow",
  });

  if (!upstream.ok) {
    return new Response("Upstream image fetch failed", {
      status: upstream.status,
      headers: CORS_HEADERS,
    });
  }

  const contentType = upstream.headers.get("Content-Type") || "image/jpeg";
  if (!contentType.toLowerCase().startsWith("image/")) {
    return new Response("Not an image", { status: 415, headers: CORS_HEADERS });
  }

  return new Response(upstream.body, {
    status: 200,
    headers: {
      "Content-Type": contentType,
      "Cache-Control": "public, max-age=3600",
      ...CORS_HEADERS,
    },
  });
}

async function handleGetDraft(urlObj, env) {
  const draftId = (urlObj.searchParams.get("id") || "").trim();
  if (!/^[a-f0-9]{6,16}$/i.test(draftId)) {
    return jsonResponse({ error: "Invalid draft id" }, 400);
  }

  const rawUrl = `https://api.github.com/repos/${env.GITHUB_OWNER}/${env.GITHUB_REPO}/contents/data/pending_drafts.json?ref=main`;
  const ghResp = await fetch(rawUrl, {
    headers: {
      Authorization: `Bearer ${env.GITHUB_TOKEN}`,
      Accept: "application/vnd.github.raw+json",
      "User-Agent": "SriLankaMediaBot-Worker/1.0",
      "Cache-Control": "no-cache",
    },
    cf: { cacheTtl: 0, cacheEverything: false },
  });

  if (!ghResp.ok) {
    return new Response(JSON.stringify({ error: "Could not load drafts from GitHub" }), {
      status: ghResp.status,
      headers: { "Content-Type": "application/json", "Cache-Control": "no-store", ...CORS_HEADERS },
    });
  }

  const store = await ghResp.json();
  const draft = store?.drafts?.[draftId];
  if (!draft) {
    return new Response(JSON.stringify({ error: "Draft not found" }), {
      status: 404,
      headers: { "Content-Type": "application/json", "Cache-Control": "no-store", ...CORS_HEADERS },
    });
  }

  return new Response(
    JSON.stringify({
      draft_id: draft.draft_id || draftId,
      card_headline: draft.card_headline || "",
      category: draft.category || "local_news",
      color_preset: draft.color_preset || "default",
      photo_candidates: draft.photo_candidates || [],
      source_name: draft.source_name || "",
    }),
    {
      status: 200,
      headers: { "Content-Type": "application/json", "Cache-Control": "no-store", ...CORS_HEADERS },
    }
  );
}

const BLOCKED_IMAGE_HOSTS = [
  "hirunews.lk",
  "shutterstock.com",
  "gettyimages.com",
  "istockphoto.com",
  "alamy.com",
  "123rf.com",
  "dreamstime.com",
  "depositphotos.com",
  "vecteezy.com",
  "tiktok.com",
  "instagram.com",
  "fbsbx.com",
];

function isCleanNewsImage(url) {
  if (!url || !url.startsWith("http")) return false;
  const lower = url.toLowerCase();
  if (lower.endsWith(".svg") || lower.endsWith(".gif") || lower.endsWith(".ico")) {
    return false;
  }
  return !BLOCKED_IMAGE_HOSTS.some((host) => lower.includes(host));
}

async function handleImageSearch(urlObj, env) {
  const q = (urlObj.searchParams.get("q") || "").trim();
  if (!q || q.length < 2) {
    return jsonResponse({ results: [], error: "Query too short" }, 400);
  }

  const results = [];

  // 1. Serper.dev Google Images (Sri Lanka localized: gl="lk")
  const serperTask = (async () => {
    if (!env.SERPER_API_KEY) return [];
    const resp = await fetch("https://google.serper.dev/images", {
      method: "POST",
      headers: {
        "X-API-KEY": env.SERPER_API_KEY,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        q,
        gl: "lk",
        hl: "en",
        num: 12,
      }),
    });
    if (!resp.ok) return [];
    const data = await resp.json();
    return (data.images || [])
      .filter((item) => isCleanNewsImage(item.imageUrl))
      .map((item) => ({
        thumb: item.thumbnailUrl || item.imageUrl,
        full: item.imageUrl,
        source: "google",
      }))
      .slice(0, 10);
  })();

  // 2. Wikimedia Commons Search (free real portraits & landmarks backup)
  const wikiTask = (async () => {
    const wUrl =
      `https://commons.wikimedia.org/w/api.php?action=query&format=json` +
      `&generator=search&gsrnamespace=6` +
      `&gsrsearch=${encodeURIComponent(q + " filetype:bitmap")}` +
      `&gsrlimit=8&prop=imageinfo&iiprop=url|mime&iiurlwidth=1200`;
    const resp = await fetch(wUrl, {
      headers: {
        "User-Agent": "SriLankaMediaBot/1.0 (https://github.com/sri-lanka-media-bot)",
        "Api-User-Agent": "SriLankaMediaBot/1.0",
      },
    });
    if (!resp.ok) return [];
    const data = await resp.json();
    const pages = Object.values(data?.query?.pages || {});
    const items = [];
    for (const page of pages) {
      const info = page?.imageinfo?.[0];
      if (!info) continue;
      if (!["image/jpeg", "image/png", "image/webp"].includes(info.mime)) continue;
      const full = info.thumburl || info.url;
      if (!full) continue;
      items.push({ thumb: full, full, source: "wikimedia" });
    }
    return items.slice(0, 6);
  })();

  const [serperRes, wikiRes] = await Promise.allSettled([serperTask, wikiTask]);
  if (serperRes.status === "fulfilled") results.push(...serperRes.value);
  if (wikiRes.status === "fulfilled") results.push(...wikiRes.value);

  return jsonResponse({ results: results.slice(0, 14) });
}

export default {
  async fetch(request, env) {
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: CORS_HEADERS });
    }

    const urlObj = new URL(request.url);

    if (request.method === "POST" && (urlObj.pathname === "/webhook" || urlObj.pathname === "/")) {
      return handleTelegramWebhook(request, env);
    }

    if (request.method === "GET" && urlObj.pathname === "/proxy") {
      return handleImageProxy(urlObj);
    }

    if (request.method === "GET" && urlObj.pathname === "/draft") {
      return handleGetDraft(urlObj, env);
    }

    if (request.method === "GET" && urlObj.pathname === "/search") {
      return handleImageSearch(urlObj, env);
    }

    return jsonResponse({ ok: true, service: "sri-lanka-media-bot-worker" });
  },

  async scheduled(controller, env, ctx) {
    // Convert UTC to Asia/Colombo (UTC+5:30)
    const slNow = new Date(Date.now() + 330 * 60 * 1000);
    const slHour = slNow.getUTCHours();
    const slMin = slNow.getUTCMinutes();

    // Daytime (6:00 AM – 11:00 PM SLST): run every 15 mins
    // Nighttime (11:01 PM – 5:59 AM SLST): run hourly (only on the :00 tick)
    const isDaytime = slHour >= 6 && slHour < 23;
    const isNightHourlyTick = !isDaytime && slMin < 15;
    if (!isDaytime && !isNightHourlyTick) {
      return;
    }

    const url = `https://api.github.com/repos/${env.GITHUB_OWNER}/${env.GITHUB_REPO}/actions/workflows/news_pipeline.yml/dispatches`;
    const resp = await fetch(url, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.GITHUB_TOKEN}`,
        Accept: "application/vnd.github+json",
        "User-Agent": "SriLankaMediaBot-Worker/1.0",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ ref: "main" }),
    });

    if (!resp.ok) {
      console.error("Failed to dispatch news_pipeline.yml:", resp.status, await resp.text());
    }
  },
};