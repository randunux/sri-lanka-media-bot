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

  const cb = update.callback_query;
  if (!cb || !cb.data) {
    return jsonResponse({ ok: true, ignored: true });
  }

  const data = String(cb.data);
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