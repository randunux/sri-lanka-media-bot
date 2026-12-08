// Complete Unicode Sinhala -> FM (4u-Samantha) converter (100% 4u-Samantha, no sans-serif fallback)
(function (global) {
  const DOTTED_CIRCLE = "\u25CC";

  function isSinhalaChar(ch) {
    const code = ch.charCodeAt(0);
    return (code >= 0x0d80 && code <= 0x0dff) || code === 0x200d;
  }

  function convertSinhalaToFM(text) {
    if (!text) return "";
    let t = String(text).replaceAll(DOTTED_CIRCLE, "");

    // 1. Repaya (ර් + ZWJ + consonant + optional vowel sign) -> move ` after consonant cluster
    t = t.replace(/ර්\u200D([\u0D9A-\u0DC6][\u0DCA-\u0DDF]?)/g, "$1`");

    // 2. Special ligatures with kombuva / vowel signs
    t = t.replace(/ද්\u200Dරෙ/g, "fø");
    t = t.replace(/ද්\u200Dරේ/g, "føa");
    t = t.replace(/ද්\u200Dරො/g, "fød");
    t = t.replace(/ද්\u200Dරෝ/g, "føda");
    t = t.replace(/ද්\u200Dර/g, "ø");

    t = t.replace(/ක්\u200Dෂෙ/g, "flI");
    t = t.replace(/ක්\u200Dෂේ/g, "flIa");
    t = t.replace(/ක්\u200Dෂො/g, "flId");
    t = t.replace(/ක්\u200Dෂෝ/g, "flIda");
    t = t.replace(/ක්\u200Dෂ/g, "laI");

    // 3. Kombuva + consonant + rakaransaya (් + ZWJ + ර) or yansaya (් + ZWJ + ය)
    const KOMBUVA_RULES = [
      ["\u0DDD", "f", "da"], // ෝ
      ["\u0DDC", "f", "d"],  // ො
      ["\u0DDA", "f", "a"],  // ේ
      ["\u0DDB", "ff", ""],  // ෛ
      ["\u0DDE", "f", "!"],  // ෞ
      ["\u0DD9", "f", ""],   // ෙ
    ];

    for (const [sign, pre, post] of KOMBUVA_RULES) {
      // With rakaransaya
      t = t.replace(new RegExp(`([\u0D9A-\u0DC6])\u0DCA\u200Dර${sign}`, "g"), `${pre}$1%${post}`);
      // With yansaya
      t = t.replace(new RegExp(`([\u0D9A-\u0DC6])\u0DCA\u200Dය${sign}`, "g"), `${pre}$1H${post}`);
      // Plain consonant + kombuva sign
      t = t.replace(new RegExp(`([\u0D9A-\u0DC6])${sign}`, "g"), `${pre}$1${post}`);
    }

    // 4. Bare rakaransaya & yansaya (without kombuva)
    t = t.replace(/([\u0D9A-\u0DC6])\u0DCA\u200Dර/g, "$1%");
    t = t.replace(/([\u0D9A-\u0DC6])\u0DCA\u200Dය/g, "$1H");

    // 5. Special consonant + vowel forms
    t = t.replace(/රැ/g, "/");
    t = t.replace(/රෑ/g, "?");
    t = t.replace(/රු/g, "re");
    t = t.replace(/රූ/g, "rE");
    t = t.replace(/ලු/g, ",=");
    t = t.replace(/ලූ/g, ",+");

    // 6. Al-lakuna (virama) — split between hook ('A') and flag ('a') consonants
    t = t.replace(/([ඛඝචඡජටඩඨඪණථබඵමවළ])\u0DCA/g, "$1A");
    t = t.replace(/([\u0D9A-\u0DC6])\u0DCA/g, "$1a");

    // 7. Remaining vowel signs
    t = t.replace(/\u0DCF/g, "d"); // ා
    t = t.replace(/\u0DD0/g, "e"); // ැ
    t = t.replace(/\u0DD1/g, "E"); // ෑ
    t = t.replace(/\u0DD2/g, "s"); // ි
    t = t.replace(/\u0DD3/g, "S"); // ී
    t = t.replace(/\u0DD4/g, "q"); // ු
    t = t.replace(/\u0DD6/g, "Q"); // ූ
    t = t.replace(/\u0DD8/g, "D"); // ෘ
    t = t.replace(/\u0D82/g, "x"); // ං
    t = t.replace(/\u0D83/g, "H"); // ඃ

    // 8. Independent vowels
    const VOWELS = {
      "අ": "w", "ආ": "wd", "ඇ": "we", "ඈ": "wE",
      "ඉ": "b", "ඊ": "B", "උ": "W", "ඌ": "W!",
      "ඍ": "R", "ඎ": "RR", "එ": "t", "ඒ": "ta", "ඓ": "ft",
      "ඔ": "T", "ඕ": "TA", "ඖ": "T!",
    };
    for (const [u, fm] of Object.entries(VOWELS)) {
      t = t.replaceAll(u, fm);
    }

    // 9. Base consonants
    const CONSONANTS = {
      "ක": "l", "ඛ": "L", "ග": ".", "ඝ": ">", "ඞ": "Ù", "ඟ": "Õ",
      "ච": "p", "ඡ": "P", "ජ": "c", "ඣ": "C", "ඤ": "[", "ඥ": "{", "ඦ": "Ì",
      "ට": "g", "ඨ": "G", "ඩ": "v", "ඪ": "V", "ණ": "K", "ඬ": "ඬ",
      "ත": ";", "ථ": ":", "ද": "o", "ධ": "O", "න": "k", "ඳ": "Ë",
      "ප": "m", "ඵ": "M", "බ": "n", "භ": "N", "ම": "u", "ඹ": "U",
      "ය": "h", "ර": "r", "ල": ",", "ව": "j",
      "ශ": "Y", "ෂ": "I", "ස": "i", "හ": "y", "ළ": "<", "ෆ": "*",
    };
    for (const [u, fm] of Object.entries(CONSONANTS)) {
      t = t.replaceAll(u, fm);
    }

    // 10. Clean up any remaining ZWJ
    t = t.replaceAll("\u200D", "");
    return t;
  }

  // Parse "**highlight** normal" into tokens with script: 'fm' | 'en'
  function tokenizeHeadline(markup) {
    const tokens = [];
    const cleaned = String(markup || "").replaceAll(DOTTED_CIRCLE, "");
    const parts = cleaned.split(/(\*\*.*?\*\*)/g);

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
              script: runIsSi ? "fm" : "en",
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
            script: runIsSi ? "fm" : "en",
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