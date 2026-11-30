# Decisions log

How to use: one entry per decision. Never edit an old entry; add a new one and mark the old one "Replaced by D-0XX". Close an open decision by setting Status to Decided and adding the test numbers that decided it.

## Decided

### D-001: Build as a pipeline, not one speech-to-speech model
- Date: 2026-11-28
- Decision: STT, then LLM, then TTS, as separate modules.
- Why: we get a text checkpoint to verify every answer, and TTS alone controls the voice.
- Wrong if: delay stays above target after tuning and callers hang up.

### D-002: Every vendor sits behind an adapter
- Date: 2026-11-28
- Decision: core/ never imports vendor code. Vendors live in adapters/ and implement core/ports.py. A swap changes config only.
- Why: STT, TTS, turn detection and LLM must be replaceable without breaking the project.
- Wrong if: a vendor swap needs changes outside adapters/ and config/.

### D-003: One frozen voice per call, no silent fallback voice
- Date: 2026-11-28
- Decision: VoiceProfile is fixed at call start. On TTS failure: retry the same voice, then a recorded line, then transfer.
- Why: a different provider or voice causes the male/female voice change.
- Wrong if: voice-consistency tests fail even with the voice frozen.

### D-004: Languages are English, Hindi, Hinglish and Telugu
- Date: 2026-11-28
- Decision: test sets, vocab, templates and guard checks cover these four.
- Why: these are the languages callers speak.
- Wrong if: real calls show other languages.

### D-005: Build with an agentic IDE (Cursor or Codex), one task per prompt
- Date: 2026-11-28
- Decision: rules in AGENTS.md, tests first, commit after every green step.
- Why: speed without losing control of the contracts.
- Wrong if: the agent keeps breaking contracts or tests despite the rules.

### D-006: Python 3.12
- Date: 2026-11-28
- Decision: use Python 3.12.
- Why: 3.13 removed the audioop module used for simple audio conversion.
- Wrong if: a needed library does not support 3.12.

### D-007: Test audio is created by us first, then grown from real calls
- Date: 2026-11-28
- Decision: record real speakers over the phone path in all four languages; add consented real calls after the pilot.
- Why: no recordings exist yet, and synthetic audio is too clean to measure accuracy.
- Wrong if: results on the test set do not match results on real calls.

## Open (decide by test results)

### D-008: Speech-to-text vendor
- Candidates: Sarvam Saaras v4, plus one comparison that supports Telugu.
- Decide by: STT report per language (word error rate, and error rate on domain words).

### D-009: Text-to-speech vendor and voice
- Candidates: Sarvam Bulbul v4 Flash or v3, plus one comparison.
- Decide by: voice-consistency test in all four languages, pronunciation review, first-audio delay.

### D-010: Turn detection and barge-in method
- Candidates: Sarvam server-side detection plus our rules, or a semantic detector.
- Decide by: 200 scripted overlap scenarios (stop time, false stops, early cut-offs).

### D-011: LLM
- Candidates: two or more, including one tuned for Indian languages.
- Decide by: question set with trap questions in all four languages, plus delay.

### D-012: Telephony and orchestration
- Candidates: keep Vobiz with a custom controller, or an Indian SIP trunk with LiveKit.
- Decide by: audio loopback and barge-in gates.

### D-013: Facts database
- Candidates: MongoDB Atlas or PostgreSQL.
- Decide by: what already holds the data, and whether exact lookups by date are easy.

### D-016: STT port gained end_audio()
- Date: 2026-11-30
- Status: Decided
- Decision: STT port gained `end_audio()`: needed to finalize file replays and tests; each vendor adapter maps it to its own finalize message.
- Why: streaming WebSocket STT providers wait for an explicit finalize/end signal before closing the result stream after pre-recorded audio finishes.