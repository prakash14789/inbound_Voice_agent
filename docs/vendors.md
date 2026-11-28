# Official docs. The agent must read these before writing any vendor code.

## Sarvam (STT: saaras:v4, TTS: bulbul:v4-flash and bulbul:v3)
- Docs home: https://docs.sarvam.ai
- Models overview: https://docs.sarvam.ai/api/getting-started/models
- Saaras (speech to text): https://docs.sarvam.ai/api/api-guides-tutorials/models/saaras
- Bulbul (text to speech): https://docs.sarvam.ai/api/api-guides-tutorials/models/bulbul
- Docs MCP server (for Cursor or Codex if MCP is supported): https://docs.sarvam.ai/_mcp/server

## Telephony
- TODO: add the Vobiz API / media streaming docs link here

## LLM vendors (add only the ones we test)
- Anthropic: https://docs.claude.com
- OpenAI: https://platform.openai.com/docs
- Gemini: https://ai.google.dev/gemini-api/docs

## Things to check in the docs before coding (do not assume)
- Which STT features work on the streaming endpoint and which only on REST or batch (for example keyterm prompting).
- Which TTS speaker IDs are valid for which model; v3 and v4-flash use different speaker names.
- Which output sample rates and formats (8 kHz, mulaw) the streaming TTS accepts.
- Which languages each model supports: English, Hindi, Hinglish, Telugu.