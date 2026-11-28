# Voice Agent (Swargaseema)
Phone voice agent. Callers speak English, Hindi, Hinglish and Telugu.
Pipeline: transport > audio > STT > turn/barge-in > router/state > facts/search > LLM > guard > TTS > audio out.
Read docs/playbook.md before any task.

## Non-negotiable rules
1. core/ never imports a vendor SDK or HTTP client. Vendor code lives only in adapters/. A test enforces this.
2. Every vendor implements an interface in core/ports.py. Do not change ports.py, models.py or errors.py without asking me first.
3. Model names, voice IDs, sample rates, thresholds and timeouts come only from config/*.yaml. Never hardcode them.
4. VoiceProfile is frozen for the whole call. Never switch voice, model or provider silently. On TTS failure: retry the same voice, then a recorded fallback line, then transfer.
5. Business facts (offers, prices, dates) come only from knowledge/facts_repo.py. Never put them in prompts or code.
6. Adapters raise only ProviderTimeout, ProviderRateLimited, ProviderBadOutput, ProviderDown.
7. Every turn writes a trace record: call_id, turn_id, per-layer input, output, version, timing, errors.
8. One audio conversion path. PCM16 inside; encode to mu-law once at output.
9. Per-call state lives in the Session object. No module-level mutable state.

## Working rules
- One task per request. Write or update tests first, then code. Run `make test` and show the output.
- Do not add dependencies or edit files outside the task without asking.
- For vendor APIs, read the official docs listed in docs/vendors.md. If a parameter is unclear, say so. Never guess.
- Python 3.12, type hints, async/await, pydantic, pytest, ruff.
- When done: list files changed, tests run, and anything not finished.
- Explain every new file in plain language (what it does, what calls it). I must be able to debug this myself.