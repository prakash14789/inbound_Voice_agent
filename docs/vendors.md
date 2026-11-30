# Official docs. The agent must read these before writing any vendor code.

## Sarvam (STT: saaras:v4, TTS: bulbul:v4-flash and bulbul:v3)
- Docs home: https://docs.sarvam.ai
- Models overview: https://docs.sarvam.ai/api/getting-started/models
- Saaras (speech to text): https://docs.sarvam.ai/api/api-guides-tutorials/models/saaras
- Saaras Realtime Streaming: https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/realtime-streaming
- Saaras Realtime WS reference: https://docs.sarvam.ai/api-reference/speech-to-text/transcribe/realtime/ws
- Saaras Which API to Use: https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/which-api-to-use
- Saaras Keyterm Prompting: https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/how-to/keyterms
- Bulbul (text to speech): https://docs.sarvam.ai/api/api-guides-tutorials/models/bulbul
- Docs MCP server (for Cursor or Codex if MCP is supported): https://docs.sarvam.ai/_mcp/server

## Sarvam STT (`saaras:v4`): Streaming vs REST vs Batch
Verified from the official Sarvam docs above:
- **Realtime Streaming (`wss://api.sarvam.ai/speech-to-text-realtime/ws`)**:
  - Supports: true interim partials (`transcript.partial`), final utterance transcripts (`transcript.final`), mid-call `config.update`, millisecond VAD tuning (`threshold`, `silence_duration_ms`, `prefix_padding_ms`, `min_speech_duration_ms`), `stream_type` (`fast`, `balanced`, `simulated`), `endpointing` (`vad`, `manual`), `mode` (`transcribe`, `translate`, `verbatim`, `translit`, `codemix` — applied to `transcript.final` only; partials are always plain transcription), `keyterms` (up to 50 terms, max 64 chars each; must be passed as a URL query param with raw WebSockets because the SDK `connect()` helper does not expose `keyterms` yet), optional segment offsets `start_s`/`end_s` (`return_timestamps=true`).
  - Language codes: `en-IN`, `hi-IN`, `te-IN`, `auto` (no separate `hinglish` code; Hinglish uses `mode=codemix` with `hi-IN` or `auto`).
  - Audio formats: raw PCM only (`linear16`, `linear32`, `mulaw`, `alaw`) mono at `8000` or `16000` Hz (other rates close with code `4000`). Max 500 ms / 16,000 bytes per frame on `stream_type=fast`.
  - **Not available on Realtime Streaming**: word-level `words` array (even with `return_timestamps=true`), transcript `confidence` score (`language_confidence` is returned only when `language_code=auto`), speaker diarization.
- **Legacy Streaming (`wss://api.sarvam.ai/speech-to-text/ws`)**:
  - Final transcript per utterance only (no partials), no mid-call `config.update`, frame-count VAD params, WAV or raw PCM only, `language_code=unknown` for auto-detect, `keyterms` via URL query param.
- **REST (`POST /speech-to-text`)**:
  - Synchronous, max 30 seconds audio, accepts WAV/MP3/AAC/M4A/OGG/FLAC/etc., supports `keyterms`, supports word-level timestamps (`timestamp_granularity=word` -> `words` array on `saaras:v4`), `language_code=unknown` for auto-detect. No partials, no diarization.
- **Batch (`POST /speech-to-text/job/v1`)**:
  - Asynchronous job up to 2 hours per file (up to 20 files/job), accepts compressed & WAV formats, supports `keyterms`, word & segment timestamps (`timestamp_granularity`), and **speaker diarization (`with_diarization`)** (Batch-only).

## Telephony
- TODO: add the Vobiz API / media streaming docs link here

## LLM vendors (add only the ones we test)
- Anthropic: https://docs.claude.com
- OpenAI: https://platform.openai.com/docs
- Gemini: https://ai.google.dev/gemini-api/docs

## Things to check in the docs before coding (do not assume)
- Which STT features work on the streaming endpoint and which only on REST or batch (documented above for `saaras:v4`).
- Which TTS speaker IDs are valid for which model; v3 and v4-flash use different speaker names.
- Which output sample rates and formats (8 kHz, mulaw) the streaming TTS accepts.
- Which languages each model supports: English, Hindi, Hinglish, Telugu.
