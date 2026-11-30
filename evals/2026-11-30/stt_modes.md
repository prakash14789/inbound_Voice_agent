# STT Modes Comparison (2026-11-30)

- **Provider / Model**: `sarvam_saaras` / `saaras:v4`
- **Run C (Baseline)**: `mode=codemix`, explicit `language_code` per clip (`hi-IN` for `hi`/`hinglish`, `te-IN` for `te`)
- **Run A (`translit`)**: `mode=translit`, explicit `language_code=hi-IN` (`hinglish` clips only)
- **Run B (Auto LID)**: `mode=codemix`, `language_code=auto` (`te_03` and `hinglish_01`)

## Side-by-Side Overview

| Clip ID | Lang | C (Baseline) Script / Swargaseema | A (translit) Script / Swargaseema | B (auto LID) Script / Swargaseema | Detected Language (C / A / B) |
| --- | --- | --- | --- | --- | --- |
| hi_01 | hi | Devanagari+Roman / No | not run (hinglish only) | not run (hinglish_01 & te_03 only) | hi / n/a / n/a |
| hinglish_01 | hinglish | Devanagari+Roman / Yes (स्वर्गसीमा) | Roman / Yes (Swargasima) | Telugu+Devanagari+Roman / Yes (स्वर्गसीमा) | hinglish / hinglish / te (seen: en, hi, te) |
| hinglish_02 | hinglish | Devanagari+Roman / Yes (स्वर्गसीमा) | Roman / Yes (Swargseema) | not run (hinglish_01 & te_03 only) | hinglish / hinglish / n/a |
| hinglish_03 | hinglish | Devanagari+Roman / No | Roman / No | not run (hinglish_01 & te_03 only) | hinglish / hinglish / n/a |
| te_01 | te | Telugu+Roman / Yes (స్వర్గసీమ) | not run (hinglish only) | not run (hinglish_01 & te_03 only) | te / n/a / n/a |
| te_02 | te | Telugu+Roman / Yes (స్వర్గసీమ) | not run (hinglish only) | not run (hinglish_01 & te_03 only) | te / n/a / n/a |
| te_03 | te | Telugu+Roman / Yes (స్వర్గసీమ) | not run (hinglish only) | Telugu+Devanagari+Roman / Yes (స్వర్గసీమ) | te / n/a / hi (seen: en, te, hi) |

## Per-Clip Transcripts Side-by-Side

### hi_01 (hi, 414.5s)

| Run | Params | Script | Swargaseema | Detected Language | First Partial / Final (ms) | Error | Transcript |
| --- | --- | --- | --- | --- | --- | --- | --- |
| C (Baseline) | `mode=codemix, explicit language_code` | Devanagari+Roman | No | hi | 914.60 / 30135.27 | none | Hello. Hello. Good morning. Hello नमस्ते sir. हाँ हिंदी हिंदी बोलिए मेरेको good morning. Good morning sir. हिंदी बात करते हैं आप? Sir, one minute sir. बस, यही तो है। Hello sir, one minute sir. |
| A (Translit) | `mode=translit, explicit language_code` | — | — | — | — | — | not run (hinglish only) |
| B (Auto LID) | `mode=codemix, language_code=auto` | — | — | — | — | — | not run (hinglish_01 & te_03 only) |

### hinglish_01 (hinglish, 63.07s)

| Run | Params | Script | Swargaseema | Detected Language | First Partial / Final (ms) | Error | Transcript |
| --- | --- | --- | --- | --- | --- | --- | --- |
| C (Baseline) | `mode=codemix, explicit language_code` | Devanagari+Roman | Yes (स्वर्गसीमा) | hinglish | 1622.44 / 31068.66 | none | Hello. Hello, Assalam Walekum. Sir, नमस्ते sir. स्वर्गसीमा office से बात कर रही हूँ sir. कहाँ से बात कर रहे हैं? स्वर्गसीमा office से। ये तो शादनगर के लिए। अच्छा, बात करिए, बात करिए। Assalam-o-Alaikum. Hello Madam, नमस्ते Madam. जी। जी Sir, तो हमको बात हुआ Madam खाली जमीन बारे में। Shadnagar के पास। कुछ interested है Madam site visit करने के लिए? Amount क्या है आपका? अ Madam अभी तो 150 square yards है तो आप? |
| A (Translit) | `mode=translit, explicit language_code` | Roman | Yes (Swargasima) | hinglish | 1571.35 / 30987.70 | none | Hello, hello, Assalam Walekum sir. Namaste sir, Swargasima office se baat kar rahe hain sir. Kahan se baat kar rahe hain? Swargasima office se. Ye toh Shahnagar ke liye. Achha, baat kariye, baat kariye. Assalam walekum. Hello madam, namaste madam. Ji ji sir, toh humse baat hua madam khaali zameen baare mein Shadnagar ke paas. Kuch interested hai madam site visit karne ke liye? Amount kya hai aapka? A Madam, abhi toh one fifty square yards hai, toh aap. |
| B (Auto LID) | `mode=codemix, language_code=auto` | Telugu+Devanagari+Roman | Yes (स्वर्गसीमा) | te (seen: en, hi, te) | 1458.44 / 31154.85 | none | Hello. Hello, Assalam Walekum. Sir, नमस्ते sir. स्वर्गसीमा office से बात कर रही हूँ sir. कहाँ से बात कर रहे हैं? स्वर्गसीमा office से। ये तो शादनगर के लिए। अच्छा, बात करिए, बात करिए। Assalam-o-Alaikum. Hello Madam, नमस्ते Madam. जी। जी Sir, तो हमको बात हुआ Madam खाली जमीन बारे में। Shadnagar के पास। कुछ interested है Madam site visit करने के लिए? Amount क्या है आपका? అ Madam, అభి తు 150 square yards హే, తో ఆప్. |

### hinglish_02 (hinglish, 156.31s)

| Run | Params | Script | Swargaseema | Detected Language | First Partial / Final (ms) | Error | Transcript |
| --- | --- | --- | --- | --- | --- | --- | --- |
| C (Baseline) | `mode=codemix, explicit language_code` | Devanagari+Roman | Yes (स्वर्गसीमा) | hinglish | 2283.19 / 31002.23 | none | Hello. Hello. जी नमस्ते जी, स्वर्गसीमा office से बात कर रही हूँ। जी जी। जी, बाद में हम तो call पर बात किया जाएगा, WhatsApp में नहीं। एक एक मिनट बात करिए madam ज़रा। हाँ जी हाँ। चांगले की। हाँ Madam, नमस्ते Madam. मेरे तो Sir से बात किया था Madam पहले मतलब open plot के लिए। details भी WhatsApp में दे दिया sir तो side से plan |
| A (Translit) | `mode=translit, explicit language_code` | Roman | Yes (Swargseema) | hinglish | 1642.86 / 31079.01 | none | Hello. Hello ji, namaste ji. Swargseema office se baat kar rahi hoon. Ji ji, baad mein hum toh call pe baat kiya tha na ji, WhatsApp pe nahi. Ek ek minute baat kariye madam zara. Haan ji haan. Changa hai. Haan Madam, Namaste Madam. Mere sir se baat kiya tha Madam pehle, matlab open plot ke liye. Details bhi WhatsApp mein de diya sir, toh saade se plan. |
| B (Auto LID) | `mode=codemix, language_code=auto` | — | — | — | — | — | not run (hinglish_01 & te_03 only) |

### hinglish_03 (hinglish, 178.13s)

| Run | Params | Script | Swargaseema | Detected Language | First Partial / Final (ms) | Error | Transcript |
| --- | --- | --- | --- | --- | --- | --- | --- |
| C (Baseline) | `mode=codemix, explicit language_code` | Devanagari+Roman | No | hinglish | 1741.58 / 31230.31 | none | Hello. हाँ। Madam. ये किधर class है madam? Actually ये Bangalore Highway पे है ma'am. Shadnagar cross करने के बाद Balanagar Junction से right लेना ma'am. Thirumalapur area में है project. बालानगर जी बालानगर आप कहाँ से बोल रही हैं Ma'am? LB Nagar से, LB Nagar से, okay okay. ये Outer Ring Road है ना Ma'am, Shamshabad के पास? हाँ कम से कम दे देंगे। |
| A (Translit) | `mode=translit, explicit language_code` | Roman | No | hinglish | 1955.98 / 31143.18 | none | Hello. Haan. Madam. Yeh kahan class hai Madam? Actually yeh Bangalore highway pe hai Ma'am. Shadnagar cross karne ke baad Balanagar junction se right lena Ma'am. Tirumalapur area mein hai project. Balanagar ji, Balanagar. Aap kahan se bol rahi hain Ma'am? LB Nagar se, LB Nagar se, okay okay, yeh Outer Ring Road hai na Ma'am, Shamshabad ke paas. Haan, kam sa baad dete hain. |
| B (Auto LID) | `mode=codemix, language_code=auto` | — | — | — | — | — | not run (hinglish_01 & te_03 only) |

### te_01 (te, 58.97s)

| Run | Params | Script | Swargaseema | Detected Language | First Partial / Final (ms) | Error | Transcript |
| --- | --- | --- | --- | --- | --- | --- | --- |
| C (Baseline) | `mode=codemix, explicit language_code` | Telugu+Roman | Yes (స్వర్గసీమ) | te | 1520.78 / 31125.09 | none | Hello. Hello sir, నమస్తే అండి. అవుతుంది. Sir చెప్పండి Sir. అన్నీ message పెట్టారు కదా, చేశాను. అర్థం కాలేదండి. Sir ఇది real estate company sir స్వర్గసీమ Sandalwood Farms అండి. యా, investment purpose గురించి enquiry చేశారు కచ్చి. ఆ సరే. Yes సార్. అసలు ఏందంటే గనక షాద్ నగర్. |
| A (Translit) | `mode=translit, explicit language_code` | — | — | — | — | — | not run (hinglish only) |
| B (Auto LID) | `mode=codemix, language_code=auto` | — | — | — | — | — | not run (hinglish_01 & te_03 only) |

### te_02 (te, 99.36s)

| Run | Params | Script | Swargaseema | Detected Language | First Partial / Final (ms) | Error | Transcript |
| --- | --- | --- | --- | --- | --- | --- | --- |
| C (Baseline) | `mode=codemix, explicit language_code` | Telugu+Roman | Yes (స్వర్గసీమ) | te | 1622.75 / 30988.89 | none | Hello. Sir, నమస్తే అండి. స్వర్గసీమ. Sir, నమస్తే Sir. స్వర్గసీమ office నుంచి మాట్లాడుతున్నాము. స్వర్గసీమ Real Estate Company అండి. number ఇయ్యి sir. Okay. ఆ. సరే, బోలియండి. |
| A (Translit) | `mode=translit, explicit language_code` | — | — | — | — | — | not run (hinglish only) |
| B (Auto LID) | `mode=codemix, language_code=auto` | — | — | — | — | — | not run (hinglish_01 & te_03 only) |

### te_03 (te, 34.06s)

| Run | Params | Script | Swargaseema | Detected Language | First Partial / Final (ms) | Error | Transcript |
| --- | --- | --- | --- | --- | --- | --- | --- |
| C (Baseline) | `mode=codemix, explicit language_code` | Telugu+Roman | Yes (స్వర్గసీమ) | te | 858.24 / 30999.71 | none | Your call has been forwarded to voicemail. The person you're trying to reach is not available. Hello. ఆ. Hello. Hello Madam, Good afternoon Madam. స్వర్గసీమ office నుంచి మాట్లాడుతున్నాను. ఆ. హా Ma'am, ఇప్పుడు WhatsApp-ఏ కిది share చేస్తాను Ma'am. అవును, నేను చెక్ చేశాను. నేను మీతో కొంచెం సేపట్లో మాట్లాడతాను. |
| A (Translit) | `mode=translit, explicit language_code` | — | — | — | — | — | not run (hinglish only) |
| B (Auto LID) | `mode=codemix, language_code=auto` | Telugu+Devanagari+Roman | Yes (స్వర్గసీమ) | hi (seen: en, te, hi) | 869.50 / 31182.12 | none | Your call has been forwarded to voicemail. The person you're trying to reach is not available. Hello. Yes. Hello. Hello Madam, Good afternoon Madam. స్వర్గసీమ office నుంచి మాట్లాడుతున్నాను. ఆ. హా Ma'am, ఇప్పుడు WhatsApp-ఏ కిది share చేస్తాను Ma'am. हाँ, अभी हाँ मैंने check किया, मैं आपसे अभी थोड़ी देर में बात करती हूँ। |

## Note on the `'detected language'` Field

- **C (`mode=codemix` with explicit `language_code`)**: Per Sarvam Realtime docs, `language` and `language_confidence` are only emitted in auto-detection mode. With explicit `language_code` (`hi-IN` or `te-IN`), the server omits `language` and `SarvamSTT` echoes the caller-supplied `lang_hint` as `Transcript.language`. Observed: hi_01=hi, hinglish_01=hinglish, hinglish_02=hinglish, hinglish_03=hinglish, te_01=te, te_02=te, te_03=te.
- **A (`mode=translit` with explicit `language_code=hi-IN`)**: `mode` changes final transcript formatting (Romanization on `transcript.final`), not language detection. Because `language_code=hi-IN` is still sent explicitly, the server omits `language` and `SarvamSTT` returns `lang_hint` (`hinglish`). Observed: hinglish_01=hinglish, hinglish_02=hinglish, hinglish_03=hinglish.
- **B (`language_code=auto`, `lang_hint=None`)**: Passing `language_code=auto` causes Sarvam to detect the spoken language dynamically and emit `language` on partials/finals (mapped by `SarvamSTT` to `en`, `hi`, `te`, or `None` if unmapped/omitted). Code-switched clips can emit multiple languages across messages, and `auto` cannot label `hinglish` separately from `hi`/`en`. Observed: hinglish_01=te (seen: en, hi, te), te_03=hi (seen: en, te, hi).
