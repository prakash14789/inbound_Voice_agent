Voice Agent: Week 1 Day-by-Day Plan and Debugging Guide
Prepared for Prakash, 28 November 2026. Version 1. This is the working companion to the Modular Architecture and Build Playbook.
Purpose of this document: for every day of week 1, you will know what you are building, why, how to check it works, and, most important, where to look when something breaks. By the end you should be able to say, for any problem, whether it is STT, TTS, the turn detector, the LLM, the facts data, our own code, the network, or a scenario we never handled.
How to use this plan: it is a pacing guide, not a deadline. There is no need to finish the project in a week. The goal is to understand each layer well enough to explain it and debug it. Stay on a day until its gate passes and you can answer its questions aloud.
Pace: treat each Day below as one unit of work and allow 1 to 2 real days for it. A comfortable week 1 is Days 1 to 3: understanding, inputs, skeleton, audio path and STT. Days 4 to 8 continue in weeks 2 and 3. The dates in the headings assume the fastest pace, so follow the day numbers, not the dates.
Part A: The debugging method (read this first, use it all week)
A.1 The pipeline in one picture
Phone → [1] Transport → [2] Audio front end → [3] STT → [4] Turn/barge-in controller → [5] Router + state → [6] Facts/search → [7] LLM → [8] Guard → [9] TTS → [10] Audio out → Phone
A bug always lives at one of these ten points, or in the wires between them. The method below finds which one.
A.2 The five tap points (record audio and text at each)
To know whether audio was already bad before it reached a component, save a copy at these points during test calls:
Tap
Where
What a bad recording here tells you
T1
Raw audio from the phone, before any processing
Bad here = phone line, network or telephony provider. Our code is innocent.
T2
After decode and resample, just before STT
Good at T1 but bad at T2 = our audio front end (resampling, decoding)
T3
Text coming out of STT
Good audio at T2 but wrong text = STT or the vocabulary list
T4
Audio coming out of TTS, before encoding for the phone
Bad here = TTS vendor or the text we sent to it
T5
Audio actually sent to the phone, after encoding
Good at T4 but bad at T5 = our encoding or output path
Rule: the first tap where the output is wrong is where the bug is. Everything before it is fine.
A.3 The six questions to ask for any bug
1.  What exactly happened, and at what time? Get the call_id and turn_id. Never debug from memory; open the trace.
2.  Which layer first produced something wrong? Read the trace turn by turn: STT text, intent, facts passed, LLM text, guard result, text sent to TTS, voice used.
3.  Is it an error or a wrong output? An error class like ProviderTimeout or ProviderRateLimited means network, vendor or limits. A wrong output with no error means logic, data or model behaviour.
4.  Does it reproduce with fake adapters? If yes, it is our code. If it only happens with the real vendor, it is that adapter or that vendor.
5.  Does it reproduce with the recorded audio replayed? If yes, it is deterministic and you can fix it and add it as a permanent test. If it appears only sometimes, suspect timing, network or load.
6.  Does it happen at one call or only when many calls run? Only under load = capacity, vendor limits, CPU or shared state.
A.4 Network problem vs vendor problem vs our code vs unhandled scenario
Evidence
Conclusion
Timeouts, dropped sockets, audio gaps, rising delay at every layer at the same moment; T1 already choppy
Network or telephony
Rate-limit or quota errors; works at 5 calls, fails at 25
Vendor limit
Only one vendor's adapter shows the problem and a swapped vendor does not
That vendor
Crash or exception with no provider error; reproduces with fakes
Our code bug
Everything ran with no errors but the answer was wrong; the router or state had no path for this case
Unhandled scenario: add the path and a permanent test
Right facts passed, wrong sentence spoken
LLM or prompt
Wrong facts passed
Retrieval or data
Wrong sentence passed the guard
Guard missing a rule
A.5 What a good trace line looks like
Every turn should produce one record like this (field names are examples; yours may differ):
call=C-1041 turn=7 t=00:48.2
audio: loss=0.4% gaps=0
stt: provider=sarvam model=saaras-v4 text="offer kya hai" conf=0.91 ms=210
turn_event: END_OF_TURN silence_ms=500
intent: offers (0.97)
facts: [offer#12 valid 01-Dec..31-Dec]
llm: provider=claude model=<name> text="..." first_token_ms=640
guard: PASS numbers=ok names=ok topic=ok
tts: provider=sarvam model=bulbul-v4-flash speaker=<id> first_audio_ms=230
voice_match: 0.97
errors: none
If you cannot fill in a line like this for a bad turn, the logging is not good enough yet. Fix the logging before you fix the bug.
A.6 Rules you follow every day
• Change one thing at a time. If two things change and it breaks, you cannot know which.
• Every bug you find becomes a permanent test the same day.
• Do not start the next day's work until today's gate passes.
• Write a 5-line end-of-day note: what I built, what I measured, what broke, why it broke, what I will do tomorrow.
Day 1 (Saturday 28 Nov): Understand, collect inputs, build the skeleton
Goal: you can explain the whole system aloud, you have the inputs, and a scripted call runs with fake components.
Block 1: Learn the mental model (about 90 minutes)
• Read playbook sections 1, 2 and 7, and Part A above.
• Without looking, explain the ten pipeline points aloud, then the five tap points.
• Why this matters: every later bug is solved by knowing which point owns which job.
Block 2: Collect inputs (about 2 hours)
• Real call recordings, as many as you can get today. Note: do you have consent for using them?
• 30-50 customer questions in Hindi, English and Hinglish.
• Current offers, prices and project facts with valid-from and valid-to dates.
• Domain word list: company, projects, localities, offer names.
• Listening cues: haan, hmm, achha, ok, theek hai.
• Check which accounts you can use today: Vobiz, Sarvam, one comparison STT, one comparison TTS, two LLMs. Start requests for higher rate limits now.
Block 3: Build the skeleton with fake adapters (about 3 hours)
1.  Create the repository using the structure from the playbook (core, adapters, config, tests, evals).
2.  Write core/ports.py (STT, TTS, LLM, TurnDetector interfaces, VoiceProfile, Transcript, AudioChunk).
3.  Write fake adapters: fake STT returns scripted text, fake LLM returns scripted replies, fake TTS returns a tone, fake transport replays a file.
4.  Write the config loader (one YAML file) and the import guard test (fails if code in core/ imports a vendor SDK).
5.  Write a scripted 5-turn call that runs with no internet.
6.  Add the session isolation test: two sessions at once must not share any state.
Done when
• The scripted call passes, the import guard passes, session isolation passes.
If it breaks: where to look
Symptom
Where the issue is
Scripted call fails
Our core code. No vendor is involved yet, so there is nobody else to blame.
Two sessions see each other's data
Shared global state in our code. Move state into the per-call session object.
Import guard fails
A vendor import slipped into core. Move it behind an adapter.
Be able to answer
• Why do we build with fake components first? Because when the real vendors are added later, any new bug can only come from the newest layer.
• What is an adapter? A thin file that converts one vendor's behaviour into our own interface, so the rest of the code never changes when we swap vendors.
Day 2 (Sunday 29 Nov): The audio path and STT
Goal: clean audio in and out on a real call, and measured speech-to-text from two vendors.
Block 1: Telephony and audio path only (morning)
1.  Write the transport adapter (Vobiz, or file replay for testing).
2.  Implement one resample step and one mu-law conversion path. Add the pre-speech ring buffer (300-500 ms).
3.  Build a loopback: audio in is played back out, with no AI.
4.  Save recordings at tap points T1, T2 and T5.
5.  Make a real phone call into the loopback.
What you are checking: gaps, clipping, pitch change, doubled conversion, missing greeting.
Test: run 100 calls (or 100 replays) and count missing greetings and audio gaps.
Block 2: STT adapters (afternoon)
1.  Write the Sarvam Saaras v4 adapter: stream audio, partial and final transcripts, domain word list, confidence.
2.  Write a second adapter (Deepgram or Soniox) against the same interface.
3.  Write the STT contract test: open, stream, partials arrive, final arrives, close, a timeout raises ProviderTimeout. Run it on both adapters.
4.  Replay your recorded calls through both. Compute word error rate, and a separate error rate for names, numbers and offer words.
Done when
• Loopback has no audible gaps, pitch unchanged, greeting plays every time.
• Both STT adapters pass the contract test, and results are saved in evals/.
If it breaks: where to look
Symptom
Where the issue is
How to prove it
Greeting missing
Transport or session start
Trace the first 2 seconds; check call-connected event vs first audio sent
Audio choppy
Network, or our output path overloaded
Check T1 first. Choppy at T1 = network. Clean at T1 but choppy at T5 = our code.
Pitch harsh or shifted
Audio conversion
Count sample-rate conversions; there must be exactly one
Wrong transcript
STT or audio
Listen to T2. Clean audio + wrong text = STT or vocabulary. Bad audio = go back to the audio path.
Names and offers misheard
Vocabulary
Add words to the domain list and re-run; error rate should drop
STT timeout
Network or vendor
Run the same file through the adapter 20 times; random timeouts = network or vendor
Be able to answer
• Why is repeated sample-rate conversion bad? Each conversion adds distortion; telephony is 8 kHz, so converting up and down creates harsh, metallic sound.
• Why a second STT vendor now? To prove the adapter design works, and to choose by numbers rather than by marketing.
• Why is there a pre-speech buffer? STT starts a moment after the caller starts speaking; without the buffer the first syllable is clipped ("cancel" becomes "cel").
Day 3 (Monday 30 Nov): Turn detection and barge-in
Goal: the agent stops when a real caller interrupts, keeps talking on "haan", and never plays an old answer after a new question. All using fake TTS and fake LLM.
Build
1.  Write the turn detector adapter (start with Sarvam server-side detection plus our rules; keep the interface ready for a second detector).
2.  Write the listening-cue filter: partial text made only of cue words does not interrupt.
3.  Write barge_in.py: on a real interruption, flush the outgoing audio, cancel TTS for that turn_id, cancel the LLM for that turn_id.
4.  Add turn IDs to everything. A reply from an older turn must be discarded.
5.  Write transcript_truncate.py: keep in history only the words the caller actually heard, then mark the cut.
6.  Add the false-alarm rule: if the caller goes silent within the resume window (about 1.5 s), the agent resumes.
Test: 200 scripted scenarios
Real interruption, "haan", cough, background TV, caller reading a number slowly, caller pausing mid-sentence, two quick questions in a row.
Measure: stop time (from first partial words to audio stopped), false stops, early cut-offs, and count of stale replies (must be zero).
Done when (proposed targets, adjust together)
• Audio stops within 800 ms for 95% of real interruptions.
• False stops under 5% of agent turns. Early cut-offs under 3%. Zero stale replies.
If it breaks: where to look
Symptom
Where the issue is
How to prove it
Agent keeps talking over the caller
Detector waiting for words, or cancel not reaching audio out
Trace: time from first partial to flush. Long gap before flush = detector. Flush issued but audio continues = output buffer not flushed.
Agent stops on "haan" or coughs
Cue list or threshold
Print the partial text at the moment of the stop
Agent cuts the caller off mid-sentence
Silence setting too short, or detector
Replay the audio; see where the pause was and what silence_ms was
Old answer plays after a new question
Turn ID not checked
Find a reply whose turn_id is older than the current one
First word of the caller missing
Pre-speech buffer not fed to STT
Compare T2 audio with the STT text for that turn
Agent thinks caller heard words they did not
History not truncated
Compare stored history with what was actually played
Be able to answer
• Why fake TTS here? So a barge-in bug can only come from STT timing, the detector or our controller, not the voice vendor.
• What is a false interruption? A sound that is not a real takeover, like a cough or "hmm". The agent should resume, not drop its answer.
• Why truncate history? Otherwise the model believes the caller heard the whole answer and gets confused on the next turn.
Day 4 (Tuesday 1 Dec): TTS, the pinned voice, and the drift test
Goal: one voice for the entire call, proven by measurement, and safe behaviour when TTS fails.
Build
1.  Write the Sarvam Bulbul adapter, then a second (Cartesia or ElevenLabs).
2.  Define the frozen VoiceProfile (provider, model, speaker, language, sample rate, pace, pitch, loudness). It is created at call start and can never change during the call.
3.  Write the text normaliser: remove markdown and symbols, expand numbers and currency into spoken form, split at clean clause boundaries.
4.  Write the failure rule: retry the same voice on a new connection; then play a pre-recorded line in that same voice; then transfer. Never switch to another voice.
5.  Write the TTS contract test, including how fast cancel() stops audio.
Test
• Voice consistency: synthesise your 200 fixed sentences, then run a 25-turn scripted call. Compare a speaker fingerprint (for example ECAPA-TDNN) and the pitch range of each reply against a reference recording of the chosen voice. Calibrate the threshold on 8 kHz audio first.
• Language switch: Hindi, English, Hinglish inside one call. The voice must not change.
• Failure drill: kill the TTS connection mid-call. The same voice must come back, or the pre-recorded line must play.
• Pronunciation review: a human listens to brand names, numbers, prices.
Done when
• No voice mismatch in any test, cancel time within target, pronunciation reviewed.
If it breaks: where to look
Symptom
Where the issue is
How to prove it
Voice changes gender or pitch
See the split below
Check which tap the change first appears at
Same config, voice changes at T4
TTS vendor behaviour. Record it, report it, consider another vendor.
Same text synthesised alone also drifts
Voice changes only after a failure or retry
Our retry code is selecting a different voice
Trace shows a different voice_profile after the error
Voice changes only after a language switch
Language or persona selection
Trace shows language change just before
Voice fine at T4, wrong on the phone
Our audio output path (encoding, resampling)
Compare T4 and T5 recordings
Robotic or strange pronunciation
Text sent to TTS (symbols, long unpunctuated text)
Read the exact text at the TTS input
Delay before the first audio
TTS vendor or network
first_audio_ms per call; random spikes = network
Be able to answer
• Why can the caller's voice not change the agent's voice here? Caller audio ends at STT. TTS receives only text and a fixed voice profile.
• Why never a silent backup voice? A different provider means a different voice, which is exactly the male-female flip you saw.
• Can we guarantee zero drift? No. We reduce the causes by design and detect what remains with the fingerprint check.
Day 5 (Wednesday 2 Dec): Facts, router, search and conversation state
Goal: the agent knows which question was asked and finds the correct facts, without using an LLM yet.
Build
1.  Load offers, prices, dates and project facts into the facts database, each with valid-from and valid-to dates and an owner.
2.  Write the facts repository: exact lookups (for example, active offers today).
3.  Write FAQ and policy search with a minimum relevance score (below it, the answer is "no match").
4.  Write the intent router with these intents: offer, price, location, amenities, availability, payment plan, site visit, booking, company info, complaint, out of scope, unclear.
5.  Write the conversation state: pending_user_question, pending_topic, awaiting_confirmation, so "yes" confirms the pending topic and a new question replaces it.
6.  Write the clarification rule: unclear or low confidence = one specific question ("Are you asking about the current offer or the price?").
Test
• Router: 1,000 labelled turns if you have them, otherwise start with your 50 and grow it. Precision and recall per intent, plus a confusion table (which intents get mixed up).
• Search: 200 questions; the right document in the top 3.
• State: "yes" after an answer, a correction, and a brand-new question each take the right path.
• Trap: ask about offers while company-profile text exists. The offer path must not see it.
Done when
• Router at least 98% on offer and price intents (adjust the target together), search 97%+, state tests pass.
If it breaks: where to look
Symptom
Where the issue is
How to prove it
Wrong intent
Router or its examples
Confusion table: which two intents get mixed
Right intent, wrong or missing facts
Retrieval or database
Query the database directly with the same filter
Expired offer returned
Valid-from or valid-to logic
Check the dates on the row
Hindi or Hinglish question finds nothing
Search model or scores
Test the same question in English; compare scores
"Yes" treated as a new question
State machine
Print awaiting_confirmation at that turn
Agent answers a question it should have refused
Unhandled scenario
Add an out-of-scope path and a permanent test
Be able to answer
• Why route before answering? So the offer path can only reach offer data. A leaked MD name is physically impossible if that data is not visible on that path.
• Why no LLM yet? To prove the facts layer alone is correct. If an LLM were added now, you could not tell whether a wrong answer was the data or the model.
Day 6 (Thursday 3 Dec): LLM, templates and the guard
Goal: the LLM writes short replies from retrieved facts only, and a guard blocks anything unsupported.
Build
1.  Write the LLM adapter for two vendors, behind one interface.
2.  Write the prompts: use only the facts provided, maximum 1-2 sentences, no unsolicited extras, say you do not know if the facts do not cover it.
3.  Write fixed templates for price, offer and terms. The LLM only chooses and fills them.
4.  Write guard.py: every number, date, name and offer code in the reply must match the facts passed this turn; the topic must match the intent; policy rules must hold.
5.  Failure handling: regenerate once; if it fails again, speak a safe line and offer a human.
6.  Write the LLM contract test.
Test
• 500 questions including traps: ask about offers when company-profile text exists; ask about a project that does not exist; ask for a discount that is not in the database; ask the same question in Hinglish.
• Guard: 300 seeded errors (wrong price, wrong date, invented offer). Count caught errors and good answers wrongly blocked.
• Change the LLM vendor in the config only and re-run the same set. Compare.
Done when
• No invented price or offer in the trap set.
• The guard catches 99% of number errors, with few good answers blocked.
• The LLM swap needed only a config change.
If it breaks: where to look
Symptom
Where the issue is
How to prove it
Wrong answer
See the three checks below
Open the trace for that turn
Facts passed were wrong
Retrieval or data
Compare the facts list with the database
Facts right, sentence wrong
LLM or prompt
Run the same facts with the second LLM; if only one fails, it is model behaviour
Sentence wrong, guard said PASS
Guard is missing a rule
Add a seeded error for this case to the guard test
Reply too long or off-topic
Prompt rules
Check the system text and the max length
Good answers blocked too often
Guard too strict
List the blocked answers; adjust matching, such as how numbers are written
Slow replies
LLM first-token delay
Per-layer timing in the trace
Only some calls time out
Network or vendor
Run the same turn repeatedly outside a call
How to tell a hallucination from a code bug
For one bad turn, compare three things: (1) the facts passed to the LLM, (2) the LLM's raw text, (3) the guard result. Wrong facts = data or retrieval. Right facts, wrong text = LLM or prompt. Wrong text that passed = guard gap. If none of those three is wrong but the call still went badly, look at the state or the turn timing.
Be able to answer
• Can this system hallucinate? Yes. We reduce it with routing, templates and a guard, and we measure it with trap questions. The guard can catch a wrong number, not every wrong meaning, so sampled human review stays.
• Why is the LLM not trusted with prices? Prices come from database rows and templates; the model never recalls them.
• Why two LLM vendors now? To prove the swap works and to choose by measured accuracy and delay.
Day 7 (Friday 4 Dec): The full call
Goal: everything together on a real phone call, with human handoff, and every failure traceable.
Build
1.  Connect all real components through the config file.
2.  Add human handoff with a short summary of the call.
3.  Add the repeat rule: never say "please repeat" more than once; ask a specific question, then offer two choices, then transfer.
4.  Add a spoken holding line if the LLM is slow, and time-outs of about 5 seconds for each vendor.
5.  Turn on the full trace record for every turn (section A.5).
Test
• Simulated callers: scripted voices in Hindi, English and Hinglish with noise, interruptions and slow speech.
• Your own phone calls: normal questions, interruptions, a long pause, a wrong number, an offer that does not exist, a language switch.
• Review every trace. For each failed call, name the layer.
Done when (proposed)
• Task completion 85%+ on simulated calls, repeat rate under 5%, no voice change, no stale replies.
• Every failed call has a trace that points to one layer.
If it breaks: where to look
Use Part A. In order: tap points T1 to T5, then the trace, then the eight-row conclusion table (A.4). Then ask: does it reproduce with fakes? with recorded audio? at one call or only many?
Be able to answer
• Which layer failed in this call, and how do you know? Name the first tap or trace field that was wrong.
• What did you change after the failure, and what test now prevents it? Every bug becomes a permanent test.
Day 8 (Saturday 5 Dec): Small load test, review, write-up
Goal: find what happens when many calls run, and write down honest results.
Do
1.  Run 10, then 25 simultaneous calls with real or recorded audio. Watch delay per layer, errors, CPU, memory.
2.  Run 100 calls back to back. Watch memory and open connections.
3.  Failure drills: block the STT service, slow the LLM, add packet loss. Check that the agent says a safe line or hands off.
4.  Write the results page: what was measured, what passed, what failed, what is next (70-call test, vendor limits, pilot).
If it breaks: where to look
Symptom
Where the issue is
How to prove it
Delay grows as calls increase
Server CPU or shared work
CPU per call; compare timing per layer at 10 vs 25 calls
Rate-limit errors at a certain number of calls
Vendor limit
Count of simultaneous streams when the first error appears
Memory grows across calls
State or buffers not cleaned up
Memory after each call; check the teardown hook
One call hears another call's data
Shared state
Re-run the session isolation test with more sessions
Failures only in bursts
Opening connections too fast
Open connections gradually and reuse them
Part B: Master troubleshooting cheat sheet
You see
First suspect
Quick proof
Customer repeats several times
STT, turn timing or noise
T2 audio vs T3 text; count early cut-offs
Transcript wrong with clean audio
STT or vocabulary
Add words; try the other STT
Agent talks over the caller
Barge-in
Time from first partial to audio flush
Stops on "haan"
Cue list
Print partial text at the stop
Old answer after new question
Turn IDs
Reply turn_id older than the current one
Male-female or pitch change
TTS, retry code, language switch or output path
First tap where it appears; trace shows voice_profile
Metallic or shifted pitch
Audio conversion
Count conversions
Audio gaps
Network or overload
T1 vs T5
Greeting missing
Transport or session start
First 2 seconds of the trace
Wrong topic
Router or context
Intent label and facts passed
Wrong price or offer
Retrieval, data or guard
Compare with database row and guard log
"Yes" misunderstood
State machine
awaiting_confirmation value
Slow replies
Any layer
Per-layer timing
Fails only with many calls
Capacity or vendor limits
Rate-limit errors, CPU per call
Crash
Our code or adapter
Error type; reproduce with fakes
Case never handled
Unhandled scenario
Add the path and a permanent test
Part C: Questions anyone might ask you (practise these)
1.  Why not use one speech-to-speech model? The pipeline gives a text checkpoint to verify every answer and keeps the voice under separate control.
2.  How do you stop the voice changing? One frozen voice profile per call, caller audio never reaches TTS, no silent backup voice, one audio conversion path, and a fingerprint check after every reply.
3.  How does barge-in work? Real words in the partial transcript trigger flush audio, cancel TTS and LLM for that turn, truncate history to what was heard, then answer the new question.
4.  How do you stop wrong answers? Route by intent, facts from the database, LLM uses only those facts, templates for money, a guard checks before speaking, and ask a question when unsure.
5.  Can it hallucinate? Yes, it can't be eliminated; we reduce and measure it.
6.  What if a vendor fails? Retry the same voice or service, then a safe pre-recorded line, then a human. Never a silent substitute.
7.  How do you change STT, TTS or the LLM? Write the adapter, pass the contract test and the golden replay, check in shadow mode, canary, then roll out or roll back with one config line.
8.  How do you know where a bug is? Tap points T1 to T5, then the trace, then the conclusion table.
9.  Is it ready for 70 calls? Not yet. Week 1 produces a measured prototype; load, vendor limits and pilot are next.
10.  What do you not know yet? Real Hindi and Hinglish accuracy, real stop times on your telephony, and vendor limits. Week 1 measures the first two.
Part D: End-of-day checklist (copy this each day)
• Gate for today passed? If not, what is left?
• What did I measure, and what are the numbers?
• What broke, which layer, and how did I prove it?
• What permanent test did I add?
• Can I answer today's "Be able to answer" questions aloud?
• What is the plan for tomorrow, in 3 lines?