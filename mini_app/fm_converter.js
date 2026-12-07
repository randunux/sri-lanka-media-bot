// Unicode Sinhala -> FM (4u-Samantha) converter + dual-font tokenizer
(function (global) {
  const CONSONANTS = {
    "ක": "l", "ඛ": "L", "ග": ".", "ඝ": ">", "ඞ": "Ù", "ඟ": "Õ",
    "ච": "p", "ඡ": "P", "ජ": "c", "ඣ": "C", "ඤ": "[", "ඥ": "{", "ඦ": "Ì",
    "ට": "g", "ඨ": "G", "ඩ": "v", "ඪ": "V", "ණ": "K", "ඬ": "ඬ",
    "ත": ";", "ථ": ":", "ද": "o", "ධ": "O", "න": "k", "ඳ": "Ë",
    "ප": "m", "ඵ": "M", "බ": "n", "භ": "N", "ම": "u", "ඹ": "U",
    "ය": "h", "ර": "r", "ල": ",", "ව": "j",
    "ශ": "Y", "ෂ": "I", "ස": "i", "හ": "y", "ළ": "<", "ෆ": "*",
  };

  const VOWELS = {
    "අ": "w", "ආ": "wd", "ඇ": "we", "ඈ": "wE",
    "ඉ": "b", "ඊ": "B", "උ": "W", "ඌ": "W!",
    "ඍ": "R", "ඎ": "RR", "එ": "t", "ඒ": "ta", "ඓ": "ft",
    "ඔ": "T", "ඕ": "TA", "ඖ": "T!",
  };

  // Only keep full consonant+vowel ligatures here so bare clusters (ක්ෂ, ප්‍ර, ශ්‍ර, etc.)
  // fall through to the consonant handler and properly attach following vowel signs (ා, ි, ේ, etc.)
  const SPECIAL_COMBINATIONS = {
    "රැ": "/", "රෑ": "?", "රු": "re", "රූ": "rE",
    "ලු": ",=", "ලූ": ",+",
  };

  const AL_LAKUNA = "\u0DCA";
  const ZWJ = "\u200D";
  const KOMBUVA_SIGNS = new Set(["\u0DD9", "\u0DDA", "\u0DDB", "\u0DDC", "\u0DDD", "\u0DDE"]);
  const FLAG_CONS = new Set([
    "ක", "ග", "ත", "න", "ප", "බ", "ම", "ය", "ල", "ව",
    "ස", "හ", "ච", "ජ", "ඩ", "ට", "ද", "ධ", "භ", "ශ", "ෂ",
  ]);

  function isSinhalaChar(ch) {
    const code = ch.charCodeAt(0);
    return (code >= 0x0d80 && code <= 0x0dff) || code === 0x200d;
  }

  function applyVowelSign(base, suffixJoin, sign, ch) {
    if (sign === AL_LAKUNA && !suffixJoin) {
      return base + (FLAG_CONS.has(ch) ? "a" : "A");
    }
    if (sign === "\u0DD9") return "f" + base + suffixJoin;       // ෙ
    if (sign === "\u0DDA") return "f" + base + suffixJoin + "a"; // ේ
    if (sign === "\u0DDB") return "ff" + base + suffixJoin;      // ෛ
    if (sign === "\u0DDC") return "f" + base + suffixJoin + "d"; // ො
    if (sign === "\u0DDD") return "f" + base + suffixJoin + "da";// ෝ
    if (sign === "\u0DDE") return "f" + base + suffixJoin + "!"; // ෞ
    if (sign === "\u0DCF") return base + suffixJoin + "d";       // ා
    if (sign === "\u0DD0") return base + suffixJoin + "e";       // ැ
    if (sign === "\u0DD1") return base + suffixJoin + "E";       // ෑ
    if (sign === "\u0DD2") return base + suffixJoin + "s";       // ි
    if (sign === "\u0DD3") return base + suffixJoin + "S";       // ී
    if (sign === "\u0DD4") return base + suffixJoin + "q";       // ු
    if (sign === "\u0DD6") return base + suffixJoin + "Q";       // ූ
    if (sign === "\u0DD8") return base + suffixJoin + "D";       // ෘ
    return null;
  }

  function convertSinhalaToFM(text) {
    if (!text) return "";
    let s = text;

    // Pre-handle repaya
    s = s.replace(/ර්\u200D([\u0D9A-\u0DC6])/g, "$1`");

    let out = "";
    let i = 0;
    while (i < s.length) {
      const bi = s.slice(i, i + 2);
      if (SPECIAL_COMBINATIONS[bi]) {
        out += SPECIAL_COMBINATIONS[bi];
        i += 2;
        continue;
      }

      // Special ligature ද්‍ර (with full vowel sign support)
      if (s.slice(i, i + 4) === "ද\u0DCA\u200Dර") {
        const sign = s[i + 4] || "";
        const applied = applyVowelSign("ø", "", sign, "ද");
        if (applied !== null) {
          out += applied;
          i += 5;
        } else {
          out += "ø";
          i += 4;
        }
        continue;
      }

      const ch = s[i];
      if (VOWELS[ch]) {
        out += VOWELS[ch];
        i++;
        continue;
      }

      if (CONSONANTS[ch]) {
        const base = CONSONANTS[ch];
        let nextIdx = i + 1;
        let suffixJoin = "";

        // Handle rakaransaya (් + ZWJ + ර) or yansaya (් + ZWJ + ය)
        if (s[nextIdx] === AL_LAKUNA && s[nextIdx + 1] === ZWJ) {
          if (s[nextIdx + 2] === "ර") {
            suffixJoin = "%";
            nextIdx += 3;
          } else if (s[nextIdx + 2] === "ය") {
            suffixJoin = "H";
            nextIdx += 3;
          }
        }

        const sign = s[nextIdx] || "";
        const applied = applyVowelSign(base, suffixJoin, sign, ch);
        if (applied !== null) {
          out += applied;
          i = nextIdx + 1;
        } else {
          out += base + suffixJoin;
          i = nextIdx;
        }
        continue;
      }

      if (ch === "\u0D82") { out += "x"; i++; continue; } // ං
      if (ch === "\u0D83") { out += "H"; i++; continue; } // ඃ
      if (ch === ZWJ) { i++; continue; }

      out += ch;
      i++;
    }
    return out;
  }

  // Parse "**highlight** normal" into word tokens with { text, script: 'si'|'en', highlight: bool }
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

        let run = "";
        let runIsSi = null;
        for (const ch of word) {
          const chSi = isSinhalaChar(ch);
          if (runIsSi === null) {
            run = ch;
            runIsSi = chSi;
          } else if (chSi === runIsSi) {
            run += ch;
          } else {
            tokens.push({
              text: runIsSi ? convertSinhalaToFM(run) : run,
              script: runIsSi ? "si" : "en",
              highlight: isHighlight,
              isSpace: false,
            });
            run = ch;
            runIsSi = chSi;
          }
        }
        if (run) {
          tokens.push({
            text: runIsSi ? convertSinhalaToFM(run) : run,
            script: runIsSi ? "si" : "en",
            highlight: isHighlight,
            isSpace: false,
          });
        }
      }
    }
    return tokens;
  }

  global.FMConverter = { convertSinhalaToFM, tokenizeHeadline };
})(window);