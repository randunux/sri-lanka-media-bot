const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
};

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

function isCleanNewsImage(url) {
  if (!url || !url.startsWith("http")) return false;
  const lower = url.toLowerCase();
  if (lower.endsWith(".svg") || lower.endsWith(".gif") || lower.endsWith(".ico")) {
    return false;
  }
  return !BLOCKED_IMAGE_HOSTS.some((host) => lower.includes(host));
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

  const geminiTask = (async () => {
    const url = `https://api.github.com/repos/${env.GITHUB_OWNER}/${env.GITHUB_REPO}/contents/data/api_usage.json?ref=main`;
    const resp = await fetch(url, {
      headers: { ...ghHeaders, Accept: "application/vnd.github.raw+json" },
      cf: { cacheTtl: 0, cacheEverything: false },
    });
    if (!resp.ok) return "⚠️ Could not read data/api_usage.json";
    const usage = await resp.json();
    if (usage.date !== todayStr) return `0 / 150 calls today (${todayStr})`;
    const calls = usage.calls || 0;
    const byModel = usage.by_model || {};
    const breakdown = Object.entries(byModel)
      .map(([m, c]) => `  • ${m}: ${c}`)
      .join("\n");
    return `${calls} / 150 calls today${breakdown ? "\n" + breakdown : ""}`;
  })();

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
      const ms = new Date(run.updated_at).getTime() - new Date(run.run_started_at).getTime();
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

  const pixabayTask = (async () => {
    if (!env.PIXABAY_API_KEY) return "Not configured in Worker";
    const resp = await fetch(
      `https://pixabay.com/api/?key=${encodeURIComponent(env.PIXABAY_API_KEY)}&q=sri+lanka&per_page=3`
    );
    const limit = resp.headers.get("X-RateLimit-Limit") || "100";
    const remaining = resp.headers.get("X-RateLimit-Remaining");
    if (remaining !== null) return `${remaining} / ${limit} requests left (60s window)`;
    return `HTTP ${resp.status}`;
  })();

  const serperLine = env.SERPER_API_KEY
    ? "Active (2,500 free queries — check serper.dev dashboard)"
    : "Not configured in Worker";

  const fbLine =
    env.FB_VOJ_PAGE_ID &&
    env.FB_VOJ_PAGE_ACCESS_TOKEN &&
    env.FB_ATHTHA_PAGE_ID &&
    env.FB_ATHTHA_PAGE_ACCESS_TOKEN
      ? "Connected (VOJ + Aththa Katha)"
      : "Partially configured";

  const [gRes, aRes, pRes] = await Promise.allSettled([geminiTask, actionsTask, pixabayTask]);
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
    `📘 <b>Facebook Auto-Publish:</b> ${fbLine}`,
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
  for (let i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i]);
  return btoa(binary);
}

function base64ToUtf8(b64) {
  const binary = atob(b64.replace(/\s+/g, ""));
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return new TextDecoder().decode(bytes);
}

async function ghReadFile(env, path) {
  const url = `https://api.github.com/repos/${env.GITHUB_OWNER}/${env.GITHUB_REPO}/contents/${path}?ref=main`;
  const headers = {
    Authorization: `Bearer ${env.GITHUB_TOKEN}`,
    Accept: "application/vnd.github+json",
    "User-Agent": "SriLankaMediaBot-Worker/1.0",
    "Cache-Control": "no-cache",
  };
  const resp = await fetch(url, {
    headers,
    cf: { cacheTtl: 0, cacheEverything: false },
  });
  if (resp.status === 404) return { exists: false, sha: null, text: "" };
  if (!resp.ok) throw new Error(`GitHub read ${path} failed: HTTP ${resp.status}`);
  const data = await resp.json();

  let text = data.content ? base64ToUtf8(data.content) : "";
  if (!text && data.download_url) {
    const rawResp = await fetch(data.download_url, {
      headers: { Authorization: `Bearer ${env.GITHUB_TOKEN}`, "User-Agent": "SriLankaMediaBot-Worker/1.0" },
      cf: { cacheTtl: 0, cacheEverything: false },
    });
    if (rawResp.ok) text = await rawResp.text();
  }

  return { exists: true, sha: data.sha, text };
}

async function ghWriteFile(env, path, text, message, sha = null) {
  const url = `https://api.github.com/repos/${env.GITHUB_OWNER}/${env.GITHUB_REPO}/contents/${path}`;
  const body = { message, content: utf8ToBase64(text), branch: "main" };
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
  if (!resp.ok) throw new Error(`GitHub write ${path} failed: HTTP ${resp.status}`);
}

async function handlePublishToFacebook(draftId, cb, env) {
  try {
    const draftsFile = await ghReadFile(env, "data/pending_drafts.json");
    const store = draftsFile.exists ? JSON.parse(draftsFile.text) : { drafts: {} };
    const draft = store?.drafts?.[draftId];
    if (!draft) {
      await answerTelegramCallback(env.TELEGRAM_BOT_TOKEN, cb.id, "Draft not found.", true);
      return jsonResponse({ ok: false, error: "draft_not_found" });
    }

    if (draft.fb_post_id) {
      await answerTelegramCallback(env.TELEGRAM_BOT_TOKEN, cb.id, "✅ Already posted to Facebook!");
      return jsonResponse({ ok: true, already_posted: true });
    }

    const isAththa = draft.page === "aththa";
    const pageId = isAththa ? env.FB_ATHTHA_PAGE_ID : env.FB_VOJ_PAGE_ID;
    const pageToken = isAththa ? env.FB_ATHTHA_PAGE_ACCESS_TOKEN : env.FB_VOJ_PAGE_ACCESS_TOKEN;

    if (!pageId || !pageToken) {
      await answerTelegramCallback(
        env.TELEGRAM_BOT_TOKEN,
        cb.id,
        "⚠️ Facebook Page credentials missing in Cloudflare Worker.",
        true
      );
      return jsonResponse({ ok: false, error: "missing_fb_secrets" });
    }

    const caption = (draft.caption || draft.facebook_post || "").trim();
    let fbResp;

    if (draft.telegram_file_id) {
      // 1. Resolve file_path from Telegram
      const fileInfoResp = await fetch(
        `https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/getFile?file_id=${encodeURIComponent(draft.telegram_file_id)}`
      );
      const fileInfo = await fileInfoResp.json();
      const filePath = fileInfo?.result?.file_path;
      if (!fileInfo.ok || !filePath) {
        throw new Error("Could not resolve Telegram photo file_id.");
      }

      // 2. Download image bytes directly from Telegram
      const imgResp = await fetch(
        `https://api.telegram.org/file/bot${env.TELEGRAM_BOT_TOKEN}/${filePath}`
      );
      if (!imgResp.ok) throw new Error(`Telegram file download HTTP ${imgResp.status}`);
      const imgBlob = await imgResp.blob();

      // 3. Publish photo + full caption to Facebook Page
      const form = new FormData();
      form.append("source", imgBlob, `post_${draftId}.jpg`);
      form.append("caption", caption);
      form.append("access_token", pageToken);

      fbResp = await fetch(`https://graph.facebook.com/v21.0/${pageId}/photos`, {
        method: "POST",
        body: form,
      });
    } else {
      // Text-only fallback
      const form = new URLSearchParams();
      form.append("message", caption);
      form.append("access_token", pageToken);

      fbResp = await fetch(`https://graph.facebook.com/v21.0/${pageId}/feed`, {
        method: "POST",
        body: form,
      });
    }

    const fbData = await fbResp.json();
    if (!fbResp.ok || fbData.error) {
      const msg = fbData?.error?.message || `HTTP ${fbResp.status}`;
      await answerTelegramCallback(env.TELEGRAM_BOT_TOKEN, cb.id, `⚠️ FB Error: ${msg.slice(0, 140)}`, true);
      return jsonResponse({ ok: false, fb_error: fbData }, 502);
    }

    const fbPostId = fbData.post_id || fbData.id || "posted";

    // Helper: delete Aththa draft completely, or shrink VOJ draft to a tiny stub for Aththa Katha
    const applyCleanup = (targetStore) => {
      if (isAththa) {
        delete targetStore.drafts[draftId];
      } else if (targetStore.drafts?.[draftId]) {
        const d = targetStore.drafts[draftId];
        targetStore.drafts[draftId] = {
          draft_id: draftId,
          page: "voj",
          fb_post_id: fbPostId,
          title: d.title || "",
          summary: d.summary || "",
          source_name: d.source_name || "",
          category: d.category || "local_news",
          photo_candidates: d.photo_candidates || [],
          person_query: d.person_query || "",
          topic_query: d.topic_query || "",
          unsplash_query: d.unsplash_query || "",
        };
      }
    };

    try {
      applyCleanup(store);
      try {
        await ghWriteFile(
          env,
          "data/pending_drafts.json",
          JSON.stringify(store, null, 2) + "\n",
          `chore(fb): clean up published draft ${draftId} [skip ci]`,
          draftsFile.sha
        );
      } catch {
        const fresh = await ghReadFile(env, "data/pending_drafts.json");
        const freshStore = fresh.exists && fresh.text ? JSON.parse(fresh.text) : { drafts: {} };
        applyCleanup(freshStore);
        await ghWriteFile(
          env,
          "data/pending_drafts.json",
          JSON.stringify(freshStore, null, 2) + "\n",
          `chore(fb): clean up published draft ${draftId} [skip ci]`,
          fresh.sha
        );
      }
    } catch (cleanupErr) {
      console.error("Post succeeded on FB, but draft cleanup failed:", cleanupErr);
    }

    // VOJ -> keep ONLY the Aththa Katha button; Aththa -> show "✅ Posted to FB"
    if (cb.message?.chat?.id && cb.message?.message_id) {
      const akLabel = draft.aththa_katha_recommended
        ? "🔥 Write ඇත්ත කතා (Recommended)"
        : "✍️ Write ඇත්ත කතා";
      const postKeyboard = isAththa
        ? [[{ text: "✅ Posted to FB", callback_data: `fb_done:${draftId}` }]]
        : [[{ text: akLabel, callback_data: `ak:${draftId}` }]];

      await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/editMessageReplyMarkup`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          chat_id: cb.message.chat.id,
          message_id: cb.message.message_id,
          reply_markup: { inline_keyboard: postKeyboard },
        }),
      });
    }

    const pageLabel = isAththa ? "Aththa Katha" : "Voice of Justice";
    await answerTelegramCallback(env.TELEGRAM_BOT_TOKEN, cb.id, `✅ Published to ${pageLabel} on Facebook!`);
    return jsonResponse({ ok: true, fb_post_id: fbPostId });
  } catch (err) {
    console.error("Facebook publish failed:", err);
    await answerTelegramCallback(env.TELEGRAM_BOT_TOKEN, cb.id, `⚠️ Publish failed: ${String(err).slice(0, 120)}`, true);
    return jsonResponse({ ok: false, error: String(err) }, 500);
  }
}

function buildVojReplyMarkup(draftId, draft, env) {
  /** @type {Array<{text: string, callback_data?: string, url?: string}>} */
  const row1 = [
    draft.fb_post_id
      ? { text: "✅ Posted to FB", callback_data: `fb_done:${draftId}` }
      : { text: "🚀 Post to Facebook", callback_data: `fb:${draftId}` },
  ];
  const miniUrl = (env.MINI_APP_URL || "").trim();
  if (miniUrl.startsWith("https://")) {
    const sep = miniUrl.includes("?") ? "&" : "?";
    row1.push({ text: "🎨 Edit Card", url: `${miniUrl}${sep}draft=${draftId}` });
  }
  const akLabel = draft.aththa_katha_recommended
    ? "🔥 Write ඇත්ත කතා (Recommended)"
    : "✍️ Write ඇත්ත කතා";
  return {
    inline_keyboard: [
      row1,
      [{ text: akLabel, callback_data: `ak:${draftId}` }],
      [
        { text: "⭐ Good", callback_data: `good:${draftId}` },
        { text: "👎 Skip Pattern", callback_data: `bad:${draftId}` },
      ],
    ],
  };
}

async function handleUpdateCard(request, env) {
  try {
    const form = await request.formData();
    const draftId = String(form.get("draft_id") || "").trim();
    const cardHeadline = String(form.get("card_headline") || "").trim();
    const category = String(form.get("category") || "").trim();
    const caption = String(form.get("caption") || "").trim();
    const imageFile = form.get("image");

    if (!/^[a-f0-9]{6,16}$/i.test(draftId) || !imageFile) {
      return jsonResponse({ ok: false, error: "Missing draft_id or image" }, 400);
    }

    const draftsFile = await ghReadFile(env, "data/pending_drafts.json");
    const store = draftsFile.exists ? JSON.parse(draftsFile.text) : { drafts: {} };
    const draft = store?.drafts?.[draftId];
    if (!draft) return jsonResponse({ ok: false, error: "Draft not found" }, 404);

    if (!draft.chat_id || !draft.photo_message_id) {
      return jsonResponse({ ok: false, error: "Older draft has no Telegram message ID" }, 400);
    }

    const finalCaption = caption || draft.caption || draft.facebook_post || "";
    const isSplit = Boolean(draft.text_message_id);

    // 1. Replace the card image right inside Telegram via editMessageMedia
    const tgForm = new FormData();
    tgForm.append("chat_id", String(draft.chat_id));
    tgForm.append("message_id", String(draft.photo_message_id));

    const mediaObj = { type: "photo", media: "attach://newcard" };
    if (!isSplit && finalCaption.length <= 1024) {
      mediaObj.caption = finalCaption;
    } else if (isSplit) {
      mediaObj.caption = "📰 Voice of Justice // යුක්තියේ හඬ (Updated Card)";
    }
    tgForm.append("media", JSON.stringify(mediaObj));
    tgForm.append("newcard", imageFile, `card_${draftId}.jpg`);

    const replyMarkup = buildVojReplyMarkup(draftId, draft, env);
    if (!isSplit) {
      tgForm.append("reply_markup", JSON.stringify(replyMarkup));
    }

    const editResp = await fetch(
      `https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/editMessageMedia`,
      { method: "POST", body: tgForm }
    );
    const editData = await editResp.json();
    if (!editData.ok) {
      return jsonResponse({ ok: false, error: editData.description || "Telegram editMessageMedia failed" }, 502);
    }

    // Grab the new telegram_file_id for the updated card
    const photos = editData.result?.photo || [];
    const newFileId = photos.length > 0 ? photos[photos.length - 1].file_id : draft.telegram_file_id;

    // 2. If split message (long caption), update the text message too
    if (isSplit && caption) {
      await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/editMessageText`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          chat_id: draft.chat_id,
          message_id: draft.text_message_id,
          text: finalCaption.slice(0, 4096),
          reply_markup: replyMarkup,
          disable_web_page_preview: true,
        }),
      });
    }

    // 3. Save updated metadata & new file_id back to pending_drafts.json
    if (cardHeadline) draft.card_headline = cardHeadline;
    if (category) draft.category = category;
    if (caption) {
      draft.caption = caption;
      draft.facebook_post = caption;
    }
    draft.telegram_file_id = newFileId;
    store.drafts[draftId] = draft;

    await ghWriteFile(
      env,
      "data/pending_drafts.json",
      JSON.stringify(store, null, 2) + "\n",
      `chore(card): update card & caption for draft ${draftId} [skip ci]`,
      draftsFile.sha
    );

    return jsonResponse({ ok: true, draft_id: draftId, telegram_file_id: newFileId });
  } catch (err) {
    console.error("Update card failed:", err);
    return jsonResponse({ ok: false, error: String(err) }, 500);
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
    fb.golden = (Array.isArray(fb.golden) ? fb.golden : []).filter((x) => x.draft_id !== draftId);
    fb.rejected = (Array.isArray(fb.rejected) ? fb.rejected : []).filter((x) => x.draft_id !== draftId);

    const now = new Date().toISOString();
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
    const updated = base ? `${base}\n- ${ruleText}\n` : `- ${ruleText}\n`;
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
      inputs: { limit: customLimit, ignore_quiet_hours: "true" },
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

  await sendTelegramMessage(env.TELEGRAM_BOT_TOKEN, chatId, `⚠️ Failed to trigger pipeline (HTTP ${resp.status}).`);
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
  if (!cb || !cb.data) return jsonResponse({ ok: true, ignored: true });

  const data = String(cb.data);

  if (data.startsWith("fb_done:")) {
    await answerTelegramCallback(env.TELEGRAM_BOT_TOKEN, cb.id, "✅ Already posted to Facebook!");
    return jsonResponse({ ok: true });
  }

  if (data.startsWith("fb:")) {
    const draftId = data.slice(3).trim();
    if (!/^[a-f0-9]{6,16}$/i.test(draftId)) {
      await answerTelegramCallback(env.TELEGRAM_BOT_TOKEN, cb.id, "Invalid draft ID.", true);
      return jsonResponse({ ok: false, error: "invalid_draft_id" });
    }
    return handlePublishToFacebook(draftId, cb, env);
  }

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

  const upstream = await fetch(parsed.toString(), { headers: { "User-Agent": ua }, redirect: "follow" });
  if (!upstream.ok) {
    return new Response("Upstream image fetch failed", { status: upstream.status, headers: CORS_HEADERS });
  }

  const contentType = upstream.headers.get("Content-Type") || "image/jpeg";
  if (!contentType.toLowerCase().startsWith("image/")) {
    return new Response("Not an image", { status: 415, headers: CORS_HEADERS });
  }

  return new Response(upstream.body, {
    status: 200,
    headers: { "Content-Type": contentType, "Cache-Control": "public, max-age=3600", ...CORS_HEADERS },
  });
}

async function handleGetDraft(urlObj, env) {
  const draftId = (urlObj.searchParams.get("id") || "").trim();
  if (!/^[a-f0-9]{6,16}$/i.test(draftId)) {
    return jsonResponse({ error: "Invalid draft id" }, 400);
  }

  try {
    const draftsFile = await ghReadFile(env, "data/pending_drafts.json");
    if (!draftsFile.exists || !draftsFile.text) {
      return jsonResponse({ error: "Could not load drafts from GitHub" }, 502);
    }

    const store = JSON.parse(draftsFile.text);
    const draft = store?.drafts?.[draftId];
    if (!draft) {
      return jsonResponse({ error: "Draft not found" }, 404);
    }

    return new Response(
      JSON.stringify({
        draft_id: draft.draft_id || draftId,
        card_headline: draft.card_headline || "",
        category: draft.category || "local_news",
        color_preset: draft.color_preset || "default",
        caption: draft.caption || draft.facebook_post || "",
        facebook_post: draft.facebook_post || "",
        photo_candidates: draft.photo_candidates || [],
        source_name: draft.source_name || "",
      }),
      {
        status: 200,
        headers: { "Content-Type": "application/json", "Cache-Control": "no-store", ...CORS_HEADERS },
      }
    );
  } catch (err) {
    return jsonResponse({ error: `Draft load failed: ${String(err)}` }, 500);
  }
}

async function handleImageSearch(urlObj, env) {
  const q = (urlObj.searchParams.get("q") || "").trim();
  if (!q || q.length < 2) {
    return jsonResponse({ results: [], error: "Query too short" }, 400);
  }

  const results = [];

  const serperTask = (async () => {
    if (!env.SERPER_API_KEY) return [];
    const resp = await fetch("https://google.serper.dev/images", {
      method: "POST",
      headers: { "X-API-KEY": env.SERPER_API_KEY, "Content-Type": "application/json" },
      body: JSON.stringify({ q, gl: "lk", hl: "en", num: 12 }),
    });
    if (!resp.ok) return [];
    const data = await resp.json();
    return (data.images || [])
      .filter((item) => isCleanNewsImage(item.imageUrl))
      .map((item) => ({ thumb: item.thumbnailUrl || item.imageUrl, full: item.imageUrl, source: "google" }))
      .slice(0, 10);
  })();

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
      if (!info || !["image/jpeg", "image/png", "image/webp"].includes(info.mime)) continue;
      const full = info.thumburl || info.url;
      if (full) items.push({ thumb: full, full, source: "wikimedia" });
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

    if (request.method === "POST" && urlObj.pathname === "/update-card") {
      return handleUpdateCard(request, env);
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

    if (request.method === "GET" && urlObj.pathname === "/privacy") {
      const html = '<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Privacy Policy</title></head><body style="font-family:sans-serif;max-width:680px;margin:40px auto;padding:0 20px;line-height:1.6;color:#1f2937"><h1>Privacy Policy</h1><p><strong>SL Newsroom Publisher</strong> is an internal publishing tool operated solely by the page administrators of <em>Voice of Justice</em> and <em>Aththa Katha</em>.</p><h2>Information &amp; Data Deletion</h2><p>This application does not collect, store, or share personal data from Facebook users. Administrators can revoke Page access anytime via Facebook <strong>Settings &amp; Privacy &rarr; Settings &amp; Business Integrations</strong>.</p></body></html>';
      return new Response(html, {
        status: 200,
        headers: { "Content-Type": "text/html; charset=UTF-8" },
      });
    }

    return jsonResponse({ ok: true, service: "sri-lanka-media-bot-worker" });
  },

  async scheduled(controller, env, ctx) {
    const slNow = new Date(Date.now() + 330 * 60 * 1000);
    const slHour = slNow.getUTCHours();
    const slMin = slNow.getUTCMinutes();

    const isDaytime = slHour >= 6 && slHour < 23;
    const isNightHourlyTick = !isDaytime && slMin < 15;
    if (!isDaytime && !isNightHourlyTick) return;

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