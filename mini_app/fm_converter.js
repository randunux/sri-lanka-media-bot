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

  const SPECIAL_COMBINATIONS = {
    "ක්‍ෂ": "laI", "ක්ෂ": "laI",
    "රැ": "/", "රෑ": "?", "රු": "re", "රූ": "rE",
    "ලු": ",=", "ලූ": ",+",
    "ද්‍ර": "ø", "ත්‍ර": ";%‍", "ප්‍ර": "m%", "ක්‍ර": "l%", "ග්‍ර": ".%",
    "බ්‍ර": "n%", "ශ්‍ර": "Y%", "ස්‍ර": "i%", "ව්‍ර": "j%", "ම්‍ර": "u%",
    "ක්‍ය": "lH", "ත්‍ය": ";H", "ද්‍ය": "oH", "න්‍ය": "kH", "ප්‍ය": "mH",
    "බ්‍ය": "nH", "ම්‍ය": "uH", "ස්‍ය": "iH", "ව්‍ය": "jH", "ල්‍ය": ",H",
  };

  const AL_LAKUNA = "\u0DCA";
  const ZWJ = "\u200D";
  const KOMBUVA_SIGNS = new Set(["\u0DD9", "\u0DDA", "\u0DDB", "\u0DDC", "\u0DDD", "\u0DDE"]);

  function isSinhalaChar(ch) {
    const code = ch.charCodeAt(0);
    return (code >= 0x0d80 && code <= 0x0dff) || code === 0x200d;
  }

  function convertSinhalaToFM(text) {
    if (!text) return "";
    let s = text;

    // Pre-handle common repaya & yansaya/rakaransaya clusters
    s = s.replace(/ර්\u200D([\u0D9A-\u0DC6])/g, "$1`");

    let out = "";
    let i = 0;
    while (i < s.length) {
      // Check 3-char and 2-char special combos first
      const tri = s.slice(i, i + 3);
      if (SPECIAL_COMBINATIONS[tri]) {
        out += SPECIAL_COMBINATIONS[tri];
        i += 3;
        continue;
      }
      const bi = s.slice(i, i + 2);
      if (SPECIAL_COMBINATIONS[bi]) {
        out += SPECIAL_COMBINATIONS[bi];
        i += 2;
        continue;
      }

      const ch = s[i];
      if (VOWELS[ch]) {
        out += VOWELS[ch];
        i++;
        continue;
      }

      if (CONSONANTS[ch]) {
        let base = CONSONANTS[ch];
        let nextIdx = i + 1;

        // Check for rakaransaya (් + ZWJ + ර) or yansaya (් + ZWJ + ය)
        let suffixJoin = "";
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
        if (sign === AL_LAKUNA && !suffixJoin) {
          // Al-lakuna (virama)
          const flagCons = new Set(["ක", "ග", "ත", "න", "ප", "බ", "ම", "ය", "ල", "ව", "ස", "හ", "ච", "ජ", "ඩ", "ට", "ද", "ධ", "භ", "ශ", "ෂ"]);
          out += base + (flagCons.has(ch) ? "a" : "A");
          i = nextIdx + 1;
        } else if (KOMBUVA_SIGNS.has(sign)) {
          if (sign === "\u0DD9") out += "f" + base + suffixJoin; // ෙ
          else if (sign === "\u0DDA") out += "f" + base + suffixJoin + "a"; // ේ
          else if (sign === "\u0DDB") out += "ff" + base + suffixJoin; // ෛ
          else if (sign === "\u0DDC") out += "f" + base + suffixJoin + "d"; // ො
          else if (sign === "\u0DDD") out += "f" + base + suffixJoin + "da"; // ෝ
          else if (sign === "\u0DDE") out += "f" + base + suffixJoin + "!"; // ෞ
          i = nextIdx + 1;
        } else if (sign === "\u0DCF") { out += base + suffixJoin + "d"; i = nextIdx + 1; } // ා
        else if (sign === "\u0DD0") { out += base + suffixJoin + "e"; i = nextIdx + 1; } // ැ
        else if (sign === "\u0DD1") { out += base + suffixJoin + "E"; i = nextIdx + 1; } // ෑ
        else if (sign === "\u0DD2") { out += base + suffixJoin + "s"; i = nextIdx + 1; } // ි
        else if (sign === "\u0DD3") { out += base + suffixJoin + "S"; i = nextIdx + 1; } // ී
        else if (sign === "\u0DD4") { out += base + suffixJoin + "q"; i = nextIdx + 1; } // ු
        else if (sign === "\u0DD6") { out += base + suffixJoin + "Q"; i = nextIdx + 1; } // ූ
        else if (sign === "\u0DD8") { out += base + suffixJoin + "D"; i = nextIdx + 1; } // ෘ
        else {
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

      // Split into words while keeping spaces
      const words = clean.split(/(\s+)/);
      for (const word of words) {
        if (!word) continue;
        if (/^\s+$/.test(word)) {
          tokens.push({ text: " ", script: "en", highlight: isHighlight, isSpace: true });
          continue;
        }

        // Split mixed word into Sinhala vs English runs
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
