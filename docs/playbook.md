This playbook answers one question: how do we build the voice agent so that STT, TTS, turn detection and the LLM can be changed at any time without breaking the project, and so that every failure (code crash, hallucination, voice change, barge-in problem) can be traced to exactly one layer?
1. The three rules that make this work
1.  Every vendor sits behind an adapter. The core code never imports Sarvam, Deepgram, Cartesia, ElevenLabs, OpenAI, Gemini or Claude directly. It only talks to our own interfaces (STT, TTS, TurnDetector, LLM, Retriever). Changing a vendor means writing or selecting one adapter and changing one line in a config file.
2.  Every adapter must pass the same contract test. A new STT, TTS, turn detector or LLM is not allowed into the project until it passes the shared test for its type. This is what stops a swap from silently breaking things.
3.  Every turn leaves a trace. Each call has a call_id, each turn has a turn_id, and every layer logs its input, output, timing and provider version under those IDs. When something goes wrong, we open the trace and see which layer produced the bad output.
Nothing in this document claims zero errors. The aim is: failures are caught early, located quickly, and never reach the customer unchecked.
2. Architecture
2.1 Layers (top to bottom is the path of one call)
#
Layer
Job
Swappable?
1
Telephony gateway
Receives call audio and plays audio back (default: your existing Vobiz connection, 8 kHz mu-law)
Yes, via a Transport adapter
2
Audio front end
Decode, resample once, noise handling, pre-speech ring buffer
Fixed code, settings in config
3
STT
Audio to text, partial and final transcripts, confidence
Yes, STT adapter
4
Turn and barge-in controller
Decides end of turn, real interruption vs "haan / ok"
Detector is swappable; controller logic is ours
5
Orchestrator
Call state, intent router, state machine, turn ownership
Ours, never vendor-owned
6
Knowledge and tools
Facts database (offers, prices), search over FAQ text, CRM actions
Retriever and tool adapters
7
LLM
Writes a short reply from retrieved facts only
Yes, LLM adapter
8
Guard
Checks numbers, names, topic and rules before anything is spoken
Ours
9
TTS
Text to audio with one pinned voice
Yes, TTS adapter
10
Audio output
Sequence control, one encoding path, playback, instant flush on interruption
Ours
11
Observability and evaluation
Traces, recordings, voice-consistency check, test suites, alerts
Runs beside the call, never inside it
2.2 Ports and adapters (the part that prevents breakage)
            +-------------------- CORE (our code) --------------------+
            |  orchestrator  |  state machine  |  guard  |  controller |
            +------+---------+--------+--------+----+----+------------+
                   |                  |             |    |
              [STT port]        [LLM port]     [TTS port]  [TurnDetector port]
                   |                  |             |    |
        +----------+------+   +-------+-----+  +-----+----+-----+
        | sarvam_saaras   |   | claude      |  | sarvam_bulbul  |
        | deepgram_nova   |   | gemini      |  | cartesia       |
        | fake_stt (test) |   | openai      |  | elevenlabs     |
        +-----------------+   | fake_llm    |  | fake_tts (test)|
                              +-------------+  +----------------+
The fake adapters are important. They return scripted outputs, so we can test the whole core with no internet, no cost and no randomness. If the core passes with fakes but fails with a real vendor, the bug is in that vendor's adapter or in the vendor's output, not in our core.
2.3 The interfaces (contracts)
These are small and stable. They are the only thing the core knows about vendors.
# core/ports.py
from typing import Protocol, AsyncIterator
from dataclasses import dataclass

@dataclass
class Transcript:
    text: str
    is_final: bool
    confidence: float | None
    language: str | None
    words: list[dict]          # word, start_ms, end_ms, confidence

@dataclass
class AudioChunk:
    pcm: bytes                 # always 16-bit PCM at the call's sample rate
    sample_rate: int
    word_marks: list[dict] | None   # for playback-cursor truncation

class STT(Protocol):
    async def open(self, call_id: str, vocab: list[str], lang_hint: str | None) -> None: ...
    async def send_audio(self, pcm: bytes) -> None: ...
    def results(self) -> AsyncIterator[Transcript]: ...
    async def close(self) -> None: ...
    version: str

class TTS(Protocol):
    async def open(self, call_id: str, voice_profile: "VoiceProfile") -> None: ...
    async def speak(self, turn_id: str, text: str) -> AsyncIterator[AudioChunk]: ...
    async def cancel(self, turn_id: str) -> None: ...      # must stop within the target time
    async def close(self) -> None: ...
    version: str

class LLM(Protocol):
    async def reply(self, turn_id: str, system: str, facts: dict,
                    history: list[dict]) -> AsyncIterator[str]: ...
    async def cancel(self, turn_id: str) -> None: ...
    version: str

class TurnDetector(Protocol):
    def on_partial(self, t: Transcript, agent_speaking: bool) -> "TurnEvent": ...
    # TurnEvent is one of: NOISE, BACKCHANNEL, REAL_INTERRUPTION, END_OF_TURN, KEEP_WAITING

@dataclass(frozen=True)
class VoiceProfile:        # frozen = cannot change during a call
    provider: str
    model: str
    speaker_id: str
    language: str
    sample_rate: int
    pace: float
    pitch: float
    loudness: float
Rules for every adapter:
• Convert vendor output into our dataclasses and nothing else. No vendor objects leak into the core.
• Never retry with a different voice or model. Retry the same one, or raise a typed error.
• Raise only our own errors: ProviderTimeout, ProviderRateLimited, ProviderBadOutput, ProviderDown. The core handles these the same way for every vendor.
• Expose version so every trace shows exactly which model produced which output.
2.4 One config file controls everything
# config/agent.v1.yaml  (versioned; a call loads exactly one version at start)
stt:
  provider: sarvam_saaras
  model: saaras-v4
  mode: codemix
  vocab_file: vocab/swargaseema_v12.txt
tts:
  provider: sarvam_bulbul
  model: bulbul-v4-flash
  speaker_id: <pinned speaker>
  language: hi-IN
  sample_rate: 8000
  pace: 1.0
  pitch: 0
  loudness: 1.0
turn:
  detector: sarvam_vad_plus_rules
  silence_ms: 500
  min_words_to_interrupt: 1
  backchannel_list: vocab/backchannels_hi_en.txt
  resume_after_false_alarm_ms: 1500
llm:
  provider: claude
  model: <chosen model>
  max_tokens: 120
  temperature: 0.1
retrieval:
  facts_db: postgres        # or mongodb, see section 4
  min_score: 0.65
guard:
  numeric_check: true
  max_regenerations: 1
Swapping a vendor = change provider and model, run the contract tests, run the golden replay (section 8). Nothing else in the repository changes.
3. What we need before we start
3.1 People
• 1 backend engineer (Python, async). 1 engineer for audio and telephony. 1 person for testing and data (can be part-time). Someone who can run Docker and Kubernetes for the load phase.
3.2 Accounts and access
• Telephony: your existing Vobiz account (or an Indian SIP trunk). Confirm it can stream raw audio over WebSocket or SIP.
• STT candidates: Sarvam, and one comparison (Deepgram or Soniox).
• TTS candidates: Sarvam Bulbul, and one comparison (Cartesia or ElevenLabs).
• LLM candidates: at least two, so the LLM adapter is proven swappable from day one.
• Higher rate limits in writing from every vendor for 70 live calls. Do this early; it can take weeks.
3.3 Data (this is the most important input)
• 5+ hours of real call recordings at 8 kHz, with consent, hand-transcribed.
• The top 20-50 customer questions, in Hindi, English and Hinglish.
• Clean source data: active offers, prices, project details, locations, site-visit rules, booking SOP, company profile. Each with an owner and a valid-from / valid-to date.
• A list of domain words: company name, project names, localities, offer names.
• A list of listening cues (haan, hmm, achha, ok, theek hai) for the barge-in filter.
• 200 fixed test sentences for voice-consistency checks.
3.4 Infrastructure
• Python 3.11+, FastAPI, asyncio.
• Redis for live per-call state.
• A facts database. Default: keep MongoDB Atlas if it is already holding your data; use PostgreSQL only if you want strict relational integrity for offers and prices. Do not move databases before the voice path is proven.
• Docker for all services; Kubernetes only at the load-test phase.
• OpenTelemetry, Prometheus, Grafana, and Langfuse (or similar) for traces.
• pytest for tests; a call simulator for scripted callers.
4. Repository structure
voice-agent/
  core/                    # NO vendor imports allowed here (enforced by a test)
    ports.py               # the interfaces in section 2.3
    session.py             # one object per call; owns state and voice_profile
    orchestrator.py        # turn loop
    state_machine.py       # greeting, intent gate, answer, confirm, handoff
    intent_router.py
    guard.py               # numbers, names, topic, policy checks
    barge_in.py            # interruption controller, cancellation, turn IDs
    transcript_truncate.py # keeps only what the caller actually heard
    errors.py              # ProviderTimeout, ProviderRateLimited, ...
  adapters/
    stt/    sarvam.py  deepgram.py  fake.py
    tts/    sarvam.py  cartesia.py  elevenlabs.py  fake.py
    llm/    claude.py  gemini.py    openai.py      fake.py
    turn/   sarvam_vad_rules.py  semantic_detector.py  fake.py
    transport/ vobiz.py  livekit_sip.py  file_replay.py   # file_replay = tests
  knowledge/
    facts_repo.py          # exact lookups for offers, prices, dates
    search.py              # FAQ and policy search with reranking
  tools/                   # CRM, booking, callback (direct functions)
  config/                  # versioned YAML files
  vocab/                   # domain words, listening cues
  tests/
    contract/              # one suite per port type, run against EVERY adapter
    unit/                  # core logic with fake adapters
    audio/                 # golden audio replays
    voice/                 # speaker-consistency checks
    barge_in/              # scripted overlaps
    accuracy/              # question sets, trap questions
    load/                  # concurrent and soak tests
  evals/                   # datasets, scoring scripts, reports
  infra/                   # Dockerfiles, Kubernetes, dashboards
Two tests that protect the structure:
1.  Import guard: a test that fails if any file under core/ imports a vendor SDK.
2.  Config guard: a test that fails if code reads a model name or voice ID from anywhere except the config file.
5. Build order: step by step
Each step has: Build, Test, Gate (must pass before moving on) and If it fails, look here. Do not skip gates. The point of building in this order is that when something breaks, only the newest layer can be the cause.
Step 0: Collect inputs (week 1)
Build: gather everything in section 3.3. Write the test sets first. Test: run a manual review of 50 recordings to confirm transcripts are correct. Gate: at least 5 hours of transcribed audio, 50 caller questions, and the facts data with owners. If it fails: nothing else should start. Bad test data makes every later result meaningless.
Step 1: Skeleton with fake adapters (week 1-2)
Build: ports.py, session.py, the turn loop, and the four fake adapters (fake STT returns scripted text, fake LLM returns scripted replies, fake TTS returns a tone, fake transport replays a file). Add config loading and the import guard. Test: a unit test runs a 5-turn scripted call end to end with no network. Add a test where two sessions run at once and cannot see each other's state. Gate: scripted call passes; the import guard passes; session isolation passes. If it fails: this is a pure code bug in our core. Fix it here, where no vendor can be blamed.
Step 2: Telephony and audio path only (week 2)
Build: the transport adapter (Vobiz or file replay), one resampling step, one mu-law path, the pre-speech ring buffer (300-500 ms), and a plain loopback: audio in is played back out. Test: play a known test recording through the loop and compare input to output. Check for gaps, clipping, pitch change and doubled conversion. Make a call from a real phone. Gate: loopback has no audible gaps, pitch is unchanged, jitter is measured and within target, greeting plays every time (run 100 calls and count missing greetings). If it fails: the fault is audio handling or telephony. This is where metallic or shifted pitch and missing greetings are found, before any AI is involved.
Step 3: STT adapter (week 2-3)
Build: the first STT adapter (Sarvam Saaras v4) with partial transcripts, the domain word list, and confidence values. Then a second adapter (Deepgram or Soniox) behind the same port. Test:
• Contract test: both adapters pass the same suite (open, stream, partials arrive, final arrives, close, timeout raises ProviderTimeout).
• Replay the 5+ hours of recordings through each adapter and compute word error rate, plus a separate error rate for names, numbers and offer words. Gate: both adapters pass the contract test; key-word accuracy meets the target agreed in Step 0 (proposed 98%); results saved in evals/. If it fails: wrong text with correct audio = STT or vocabulary problem. Wrong text with bad audio = go back to Step 2.
Step 4: Turn detection and barge-in, with fake TTS (week 3-4)
Build: the turn detector adapter(s), barge_in.py, the listening-cue filter, turn IDs, the cancellation path, and transcript_truncate.py. Use the fake TTS (a tone with word marks) so voice vendors cannot confuse the result. Test: scripted overlaps (200 cases): real interruption, "haan", cough, TV in the background, caller reading a number slowly, caller pausing mid-sentence. Measure stop time, false stops, early cut-offs, and whether a stale reply ever plays after a new question. Gate: stop time and false-stop targets met (proposed: audio stops within 800 ms for 95% of real interruptions; false stops under 5%; early cut-offs under 3%); zero stale replies. If it fails: because TTS and LLM are fake, the fault is in STT timing, the detector, or our controller. That is the whole reason barge-in is built before the real voice.
Barge-in behaviour to implement (all of it, in this order):
1.  Agent speaks; caller makes sound.
2.  Partial transcript contains real words (not only listening cues) = real interruption.
3.  Flush outgoing audio, cancel TTS for that turn_id, cancel LLM for that turn_id.
4.  Record where the agent was cut off; keep only the words the caller actually heard in history.
5.  Feed the buffered pre-speech audio into STT so the first syllable is not lost.
6.  Wait for the end of the caller's turn, then answer the new question.
7.  If it was a false alarm (silence within the resume window), resume speaking. For legal lines and OTP or amount read-backs, interruption can be switched off for that sentence only.
Step 5: TTS adapter and voice lock (week 4-5)
Build: the first TTS adapter (Sarvam Bulbul) and a second (Cartesia or ElevenLabs). Add the frozen VoiceProfile, the text normaliser (remove symbols, expand numbers and currency, split at clean clause boundaries), and the retry rule: same voice, new connection; then a pre-recorded line in that same voice; then transfer. Never a silent switch. Test:
• Contract test on both adapters, including cancel() timing.
• Voice-consistency test: synthesize the 200 fixed sentences, plus a 25-turn scripted call. Compare a speaker fingerprint (for example ECAPA-TDNN) and pitch range of every reply with a reference recording. Calibrate the threshold on 8 kHz audio first.
• Language-switch test: Hindi, English, then Hinglish in one call; the voice must not change.
• Failure test: kill the TTS connection mid-call; confirm the same voice returns or the pre-recorded line plays. Gate: no voice mismatch across all tests; cancel time meets target; pronunciation of brand names and numbers reviewed by a human listener. If it fails: voice change with the same config = vendor behaviour (record it, report it, consider another vendor). Voice change only after a failure or language switch = our retry or config code. Voice change only on the phone = audio path (Step 2).
Step 6: Facts, router and LLM with the guard (week 5-6)
Build: the intent router, the facts repository (offers, prices, dates with valid-from / valid-to), FAQ search with a minimum score, the LLM adapter (two vendors), prompts that allow the LLM to use only the facts passed in, fixed templates for price, offer and terms, and guard.py (numbers, dates, names, topic, policy). Add pending_user_question, pending_topic and awaiting_confirmation to the state, so a "yes" is treated as confirmation and not as a new question. Test:
• Router: 1,000+ labelled turns; precision and recall per intent.
• Search: 200 questions; right document in the top 3.
• LLM: 500 questions including traps (ask about offers while company-profile text is available; ask about a project that does not exist; ask for a discount that is not in the database).
• Guard: 300 seeded errors (wrong price, wrong date, invented offer); count how many are caught and how many good answers are blocked.
• State: "yes" after an answer, a correction, and a brand-new question each take the correct path. Gate: no invented price or offer in the trap set; guard catches 99% of number errors; router 98%+ on offer and price (targets to be agreed). If it fails: wrong intent = router or its training data. Right intent, wrong fact = retrieval or database. Right facts, wrong sentence = LLM or prompt. Wrong sentence got through = guard.
Step 7: Full call with real vendors (week 6-7)
Build: connect everything. Add human handoff with a summary. Add "never say please repeat more than once": ask a specific question, then offer two choices, then transfer. Test: simulated callers (scripted voices in Hindi, English and Hinglish, with noise, interruptions and slow speech), then your own team making real phone calls. Review every call trace. Gate: task completion 85%+ on simulated calls; repeat rate under 5%; no voice change; no stale replies; every failed call has a trace that points to one layer. If it fails: use the failure table in section 7 to find the layer, then go back to that step's test and add the failing case permanently.
Step 8: Load, soak and failure drills (week 7-8)
Build: admission control (maximum live calls; overflow goes to a queue or a human), connection pooling, gradual connection opening, time-outs of about 5 seconds, a spoken holding line if the LLM is slow, a second LLM provider ready to use. Test:
• Concurrent: 10, 25, 50, 70 and 100 live calls with real audio.
• Consecutive: 500 calls back to back; watch memory, open sockets and leftover state.
• Soak: 70 calls held for 2 hours.
• Drills: kill one server, block the STT service, slow the LLM, add packet loss. Gate: delay at 70 calls within 25% of delay at 10 calls; failed calls under 0.5%; no memory growth; no voice or accuracy drop under load. If it fails: CPU use per call, vendor limits and shared state are the usual causes. The per-layer timings in the traces show which one.
Step 9: Pilot (week 9-10)
Build: route 5-10% of real calls to the agent. Add daily review of sampled calls. Test: the same metrics as Step 7, on live traffic. Gate: no critical error (wrong price, wrong offer, wrong voice) over the pilot; then increase slowly.
Step 10: Improve (continuous)
Fine-tune only where tests show a need, and never train prices or offers into a model. Order: prompts and word lists first; then the small intent classifier; then the LLM only if it still fails. Keep hold-out test calls that are never used in training, and keep one-click rollback.
6. Testing while building: the five test types
Test type
What it proves
When it runs
Contract tests
A vendor adapter behaves like every other adapter of its type
On every adapter change
Unit tests with fakes
Our core logic is correct with no vendor involved
On every commit
Golden replays
The same recorded audio gives acceptable results after any change
Before merging any swap
Scripted scenarios
Barge-in, noise, language switching, failures
Nightly
Load and soak
The system holds under 70 calls and many consecutive calls
Before every release
CI rule: nothing merges if contract tests, unit tests or golden replays fail, or if a metric gets worse than the stored baseline by more than the agreed margin.
7. Finding what broke: failure table
What you see
Most likely layer
First check
Crash or exception
Core code or an adapter
Error type: our error class = adapter; anything else = core. Reproduce with fakes.
Greeting missing
Transport or session start
Step 2 loopback; trace the first 2 seconds of the call
Audio choppy or gaps
Audio path or overload
Packet loss and gap counters; CPU use
Pitch harsh or shifted
Audio conversion
Count sample-rate conversions (must be one)
Male/female voice change
TTS config, language switch or fallback
Trace shows voice_profile and provider version on every reply; check for retry or language-switch events
Customer must repeat
STT, turn timing or noise
Compare transcript with audio; check early cut-off count and silence setting
Agent talks over customer
Barge-in
Trace shows time from first partial transcript to audio flush
Old answer plays after new question
Turn IDs and cancellation
Look for a reply with a turn_id older than the current one
Agent answers about the wrong topic
Router or context
Trace shows intent label and which facts were passed to the LLM
Wrong price or offer
Retrieval, database or guard
Compare spoken value with the database row and the guard log
"Yes" treated as a new question
State machine
Check awaiting_confirmation in the state at that turn
Slow replies
Any layer
Per-layer timing in the trace: STT, router, retrieval, LLM first token, TTS first audio
Failures only at high call counts
Capacity or vendor limits
Rate-limit errors, CPU per call, connection reuse
To tell a hallucination from a code bug, compare three things for the bad turn: the facts passed to the LLM, the LLM's raw text, and the guard result. If the facts were wrong, it is retrieval or data. If the facts were right and the text was wrong, it is the LLM or prompt. If the text was wrong and the guard passed it, the guard needs a new rule.
8. Swapping a component safely: the checklist
Use this every time we change STT, TTS, turn detection or LLM.
1.  Write or select the adapter for the new vendor. Nothing outside adapters/ changes.
2.  Run the contract test for that port type. It must pass completely.
3.  Run the golden replay on the stored recordings and question sets. Compare with the baseline numbers in evals/.
4.  Run the type-specific test:
    ◦ STT: word error rate and key-word accuracy.
    ◦ TTS: voice-consistency test and pronunciation review.
    ◦ Turn detection: the 200 barge-in scenarios.
    ◦ LLM: the 500-question trap set and the guard results.
5.  Shadow mode: run the new component beside the live one on real calls, without using its output, and compare.
6.  Canary: send 5% of calls to the new config; watch the dashboard for a day.
7.  Roll out or roll back. Config versions are saved, so rollback is changing one line back.
Never swap two components at once. If STT and LLM are both changed and accuracy drops, there is no way to tell which one caused it.
9. Observability: what every trace must record
For every turn: call_id, turn_id, timestamp, audio quality counters, STT text and confidence, turn event (end of turn, interruption, listening cue), intent and its confidence, facts passed to the LLM, LLM raw text, guard result, the text sent to TTS, voice_profile used, provider and model versions for each layer, time spent in each layer, and any error. Recordings are stored with restricted access because they contain personal data.
Dashboards: delay per layer, failed calls, barge-in stop time, false stops, repeat rate, voice-match scores, guard blocks, vendor errors, live calls and CPU per server.
Alerts: voice-match score below threshold, guard blocking more than normal, any rate-limit error, delay above target, memory growth.
10. Capacity and cost notes (verify before budgeting)
• Plan about 10-25 sessions per 4-core server; for 70 live calls start with 7 servers plus 1 spare and reduce only after the load test.
• Check vendor limits for concurrent STT streams, voice streams and LLM requests per minute, and get higher limits in writing.
• Cap live calls. Extra callers go to a queue or a human so existing calls never degrade.
• Prices change; re-check every vendor price at Step 0 and again before the pilot.
11. Open decisions to settle in Steps 0-1
Decision
Default
Settle by
Telephony: keep Vobiz or move to an Indian SIP trunk into LiveKit
Keep Vobiz until a test shows it is the problem
Step 2 results
Orchestration: custom FastAPI controller or LiveKit Agents
Pick the one that passes the Step 4 barge-in gate
Step 4
Facts database: MongoDB Atlas or PostgreSQL
Keep what already holds your data
Step 0
STT, TTS, LLM vendors
Two candidates each, chosen by numbers
Steps 3, 5, 6
Data must stay in India?
Unknown
Before choosing any LLM
Legal: AI disclosure, call recording consent, TRAI and DPDP rules
Check with a lawyer
Before the pilot
12. What to do this week
1.  Gather the recordings, questions, facts data and domain word list.
2.  Create the repository with the structure in section 4.
3.  Build ports.py, the four fake adapters and the import guard (Step 1).
4.  Write the contract test suites for STT, TTS, LLM and turn detection before writing any real adapter.
5.  Request higher vendor limits in writing.
The test sets and contract tests come first. Everything built after them can then be checked automatically, and any swap of STT, TTS, turn detection or LLM is just a config change that must pass those same tests.