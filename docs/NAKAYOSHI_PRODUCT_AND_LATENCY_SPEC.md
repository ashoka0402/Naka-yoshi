# Nakayoshi — Product and Ultra-Low-Latency Implementation Specification

**Status:** proposed implementation roadmap, 2026-11-28  
**Audience:** Codex and project contributors  
**Product:** Nakayoshi (repository: Naka-yoshi)  
**Scope:** one human, four AI friends, multilingual real-time group voice.

## 0. Instructions for Codex

Treat this document as the latest product direction and engineering requirements, not as a claim that features already exist. Read the existing README, docs/implementation.md, docs/validation.md, the original AI_Group_Friends_Architecture_and_Build_Plan.md, source and tests before editing. Inspect the actual current branch and working tree. Preserve the existing UI, working adapters, protocol compatibility and correctness invariants unless an explicitly documented migration is necessary. Reconcile older design documents with this direction; report conflicts, do not silently discard functioning code.

Implement incrementally, with runnable vertical slices and regression tests. For each milestone: inspect, plan, implement, test, measure, document limitations. Do not claim latency, language support, provider access or live integration without evidence. Do not introduce mandatory paid services, paid fallback, credentials in source, or external transfer of conversation data without opt-in. Prefer a working local path, optional cloud adapters and deterministic mocks. Do not perform broad unrelated refactors. Respect existing repository conventions. Do not deploy or incur charges by default.

## 1. Vision

Nakayoshi is a simulated friend group, not four assistants answering one human sequentially. The human joins an existing social dynamic, listens or participates at will. Friends react to one another, disagree, banter, initiate topics, pause naturally and maintain individual identities. Hindi, English and natural Hinglish code-switching are first-class; additional languages are capability-dependent.

Product line: **Not another assistant. A place in the conversation.**

Core differentiator: a real-time multiparty Social Intelligence Engine, with predictable floor ownership, natural conversational rhythm, and low-latency predictive inference. Simulate social behavior transparently; do not claim actual consciousness, genuine emotions or real off-screen lives.

## 2. Current repository baseline and constraints

At planning time, README describes v0.2.0 as a diagnostic prototype: Next.js call room, FastAPI worker, four offline voice fixtures, diagnostic PCM plus local LiveKit/WebRTC. Microphone input is captured for interruption, not transcribed. No live LLM or hosted voice provider yet. Existing architecture includes a serial I/O-free reducer, generation/revision fences, client audio-thread gate, server task cancellation, final writer fence, immutable per-reply RTC SID, separate completion/drain, bounded queues, conservative playback receipts, ephemeral input and single-room admission.

Relevant directories: apps/web, services/api, services/room, services/room/adapters, services/room/media, packages/protocol, eval, scripts, docs, infra. Protocol source of truth: services/room/protocol.py; regenerate through npm run protocol after changes.

Preserve these hard invariants:
- At most one primary audible AI grant; no stale generation can revive after cancellation.
- Human microphone stays active during interruption and AI playback.
- A canceled, unplayed or uncertain utterance must not become heard conversational history. Commit only reliable playback-aligned complete clauses.
- Transport/media binding is unique and never reused; late results are fenced at sender and receiver.
- Reconnect creates a fresh room incarnation, invalidating prior leases and events.
- Bounded buffers, queues, tasks and autonomous exchanges; explicit cleanup on leave.
- No raw audio or conversation text in diagnostics by default; external audio/text and billable fallback denied by default.

Known blocker: README reports real LiveKit startup restricted by prior execution environment, receiver-side playback evidence uncalibrated, browser/acoustic verification incomplete. Run real WebRTC and browser loopback tests on an unrestricted machine and calibrate receiver-side evidence BEFORE live AI beta. Do not weaken conservative uncertain-history behavior to make a demo look better. Retain offline diagnostic transport as an executable correctness harness.

## 3. Character design

Initial editable persona defaults, not rigid stereotypes:

| Friend | Core personality | Conversational behavior | Voice direction |
|---|---|---|---|
| Kaito (male) | Charismatic, playful, spontaneous | Banter, jokes, initiates topics, challenges Shin | Energetic, casual, expressive |
| Shin (male) | Rational, composed, independent | Dry humor, constructive disagreement, practical perspective | Deep, measured |
| Yuki (female) | Thoughtful, attentive, emotionally perceptive | Listens, asks gentle questions, respects silence, occasionally disagrees | Warm, soft, expressive |
| Sakura (female) | Curious, lively, mischievous | Games, playful arguments, random topics, laughter | Bright, energetic |

Give each a stable ID, voice ID, persona prompt, interests, humor preferences, typical turn length, language preference, energy and mutable simulated mood. Personality traits affect participation probability and wording but never force a predictable reaction. Avoid canned repetitive character gimmicks. Let friends occasionally behave outside their typical roles.

Relationship graph: Kaito–Shin friendly rivalry, Kaito–Sakura chaotic duo, Shin–Yuki mutual respect, Yuki–Sakura close friendship; all six AI-to-AI edges and four human-to-AI edges have their own conversational context. Initial defaults are editable; evolve them slowly from observable shared experiences. No jealousy or exclusion mechanics designed to increase attachment.

Memory design: common heard conversation log, per-persona relevant memories, consent-scoped private conversation history, shared events and inside jokes. Never leak private conversations to other friends without permission. Allow inspect/edit/delete/disable, retention settings and session-only mode. Distinguish user-stated facts, fictional lore, inferences and uncertain summaries. Do not invent real memories or treat inferred emotion as fact.

## 4. Non-negotiable social rules

1. Human priority: when the human starts speaking, all AI speech and reactions yield immediately; do not play a backchannel over the human. Keep capture continuous. Restore playback only after confirmed false interruption and a valid grant.
2. Shared awareness: all friends receive the same committed, heard group conversation, plus permitted individual context.
3. Selective participation: one person may answer, others may listen; silence is a legitimate result.
4. Independent perspectives: friends may disagree respectfully with the user and each other; avoid automatic validation, repetitive advice and assistant-style monologues.
5. Autonomous dialogue: AI friends can talk amongst themselves in an explicitly enabled hangout/spectator mode, including when the human is muted. Never require human replies or initiate endlessly. Default mode should not start conversations from mere silence; user can pause autonomous mode immediately.
6. AI-to-AI interruption is allowed only via controlled handoff or short explicitly authorized reactions. Human floor always overrides. Start with a single audible track/grant; experiment with bounded overlap only after correctness and acoustic testing.
7. Addressed names and explicit UI selection get priority; avoid routing incidental name mentions as vocatives.
8. Adapt to Hindi/English/Hinglish, colloquial phrasing, pronunciation, individual speaking styles and user preferences. Do not translate everything into one language.
9. Natural pauses, hesitation, short clauses, nonverbal reactions, silence and repair of misunderstandings matter more than constant speech.
10. Never guilt users for leaving, manufacture dependency, claim exclusivity, discourage human friendships, manipulate engagement or pretend fictional events happened in the real world. Do not present this as professional mental-health care. In high-risk situations, prioritize appropriate human support.
11. Maintain clear AI identity and user controls for mute, stop, leave, autonomy, voice, memory and privacy.
12. No simulated voices of real people without appropriate consent; use original or licensed voices.

Example interaction (fictional):
- Human: "Yaar, aaj kuch bhi productive nahi hua."
- Kaito: "Koi baat nahi bhai. Shin bhi aaj tak boring rehne ke alawa kuch productive nahi kar paya."
- Shin: "That was unnecessary."
- Sakura: [brief laugh] "But he's not entirely wrong."
- Yuki: "Wait, tum tired ho ya kuch hua hai aaj?"
- Human: "Bas motivation nahi hai."
- Shin: "Maybe you need some rest rather than more motivation."
- Kaito: "For once, I agree with him."
- Sakura: "Historic moment."

This is illustrative, not a script or required number of replies. The group can stop earlier, or the human can interrupt at any point.

## 5. Social experiences and feature backlog

- Independent memories and recurring inside jokes, nicknames and shared history.
- Spectator mode: listen to friends discuss anime, technology, games, philosophy or casual topics without mic use; explicit opt-in with turn/time caps.
- Side conversations: agents address each other directly; user can take the floor any time.
- Dynamic simulated energy, curiosity, mood and relationship chemistry. Keep state interpretable, slowly varying and non-manipulative.
- Nonverbal reactions: optional laughter, sighs, surprise, hesitation, varied pitch and pacing, constrained by floor rules and actual voice-model capability.
- Individual fictional hobbies, interests, aspirations and daily anecdotes, clearly identified as fictional.
- Comfortable silence and ambient hangout while studying/working; do not demand attention.
- Spatial stereo audio, consistent position for each friend, mono/accessibility option; headphone-first testing.
- Private one-to-one conversations, dynamic group size, user-selectable friends.
- Group rituals, movie nights, games, quizzes, debates, shared-screen discussion (explicit permissions; never capture silently).
- Contextual humor, gradual personality evolution, multilingual banter, conversation repair.
- Emergent topics instead of rigid trees. Avoid engagement-maximizing loops.

Prioritize real-time dialogue and interruption correctness over activity features and UI embellishments.

## 6. System architecture

One room orchestrator owns authoritative state; four logical agents, not four permanently generating voice sessions. Initially keep floor controller, context manager, social arbiter and scheduler co-located in one process. Use asynchronous bounded worker tasks for providers. Scale by rooms only when required; Redis is optional, not an MVP requirement.

```mermaid
flowchart TD
 H[Human microphone] --> M[WebRTC / LiveKit]
 M --> V[Streaming VAD and ASR]
 V --> P[Predictive turn detector]
 V --> C[Shared conversation state]
 P --> O[Room orchestrator / floor reducer]
 C --> O
 O --> S[Social participation / next speaker]
 S --> A[Selected persona / fast LLM]
 C --> D[Deep reasoning and memory workers]
 D --> A
 A --> T[Streaming TTS or native voice adapter]
 T --> B[Bounded speculative audio buffer]
 B --> F[Generation-fenced playback]
 F --> M
 M --> H2[Human headphones / speaker]
 H --> K[Local interruption gate]
 K --> F
 F --> R[Playback evidence / committed clauses]
 R --> C
```

Two experimental voice paths, same controller and user experience:
A. Predictive streaming ASR -> LLM -> TTS, preferred for fine-grained floor control and explicit text/alignment.  
B. Native speech-to-speech (Gemini Live or compatible open-weight model) for expressive conversation; never bypass floor gate, cancellation, conservative history or participant identity. If provider does not expose usable alignment, mark history uncertain rather than inventing heard text.

Proposed internal modules (adapt names to existing repo):
| Engine | Responsibility | Priority |
|---|---|---|
| Reflex | Local interruption and cached reactions | P0 |
| Floor Control | Authoritative leases, arbitration, race protection | P0 |
| Predictive Thought | Partial transcript and speculative response | P0 |
| Audio Streaming | Persistent media, TTS buffering, cancellation | P0 |
| Social Intelligence | Persona-conditioned participation | P0 |
| Shared Conversation State | Shared heard history, isolated memories (not consciousness) | P1 |
| Dual Brain | Fast dialogue and asynchronous deep tasks | P1 |
| Adaptive Rhythm | Natural pauses and timing | P1 |

## 7. Speaker selection and floor protocol

Use cheap deterministic features first; optionally add a small role-conditioned ranker. Avoid an expensive synchronous LLM call for each of four agents on each turn. Output SPEAK, LISTEN, REACT, REQUEST_FLOOR or WAIT. Compute desire-to-speak from explicit addressing, intent, topic relevance, personality, current turn ownership, relevance of memory, recency, fairness, novelty, social state and confidence. Penalize repetition, recently speaking, uncertainty and exhausted autonomy budget. Thresholds and weights are tunable, not hard-coded truth. Human input is a hard constraint outside the score.

Example pseudocode:
```python
if human_speaking or user_paused:
    invalidate_generation_and_cancel()
    return LISTEN
candidates = rank_personas(committed_context, partial_context, room_state)
candidate = select_above_threshold(candidates)
if candidate is None:
    return WAIT
prepare_speculatively(candidate, transcript_revision, generation)
if endpoint_confirmed and still_valid(candidate, generation, transcript_revision):
    grant_floor_and_release_buffer(candidate)
```

Only the reducer grants speaking rights. Prediction is not authorization to emit media. Every async operation carries room incarnation, turn ID, revision, generation ID, persona ID and unique media binding. Reject stale completion at all boundaries. One renewable primary speaking lease, bounded wait, cancellation token and explicit drain/release. Use deterministic tie breaks, cooldowns and optional per-agent invitations. Permit no autoplay loop without explicit autonomous mode; cap consecutive AI turns, elapsed autonomous time and spend. Give a visible pause/stop control.

For AI-to-AI communication, pass typed text/events internally, not audio -> ASR -> text. Deliver speculative text for candidate preparation only; authoritative history advances on heard clauses. Keep semantic text, audio timing/alignment, speaker identity and permitted prosody metadata distinct. If prior audio is interrupted, discard next-speaker draft based on unheard text or revalidate it against committed context.

## 8. Latency strategy

Goal: eliminate artificial computation delays without rushing humans. Start useful computation during speech, delay audible output until turn/floor confirmation. Benchmark correctness and response naturalness alongside speed.

### 8.1 Twelve concrete optimizations

1. **Predictive Thought Engine:** stream partial ASR, trigger memory lookup and drafting on stable prefixes. On transcript revisions, invalidate incompatible drafts; do not speak unverified content or perform external side effects speculatively. Start with one candidate and bounded speculation budget.
2. **Next-speaker prediction:** estimate likely responding persona during human/AI speech. Prefetch only top candidate; optionally top two if measured benefit warrants extra cost. Re-rank on committed context before grant.
3. **Two-brain architecture:** small low-TTFT model for casual dialogue, reactions and short replies. Deep reasoning, external tools, memory compaction and summaries run off the audio critical path; return results only if still relevant.
4. **Instant Reaction Engine:** pre-generate or license several short voice-specific clips (chuckles, “Hmm”, “Achha”, “Seriously?”). Cache in memory, normalize loudness, vary usage/cooldowns, authorize only after human turn or permitted AI boundary. Avoid misleading filler or canned empathy.
5. **Zero-transcription AI-to-AI:** share text and heard-clause events directly. Do not re-transcribe AI output. Native voice adapters need explicit capability checks for transcript/alignments.
6. **Warm connections:** persistent STT streams, TTS WebSockets and RTC connections, reuse HTTP clients, prewarm local models, bounded session pools, heartbeats, reconnect with jitter and deadlines.
7. **Shared context/KV caching:** one common history, per-agent persona and scoped memory. Reuse compatible model prefixes only if supported; never leak private context. Keep recent turns plus concise incremental summaries.
8. **Streaming micro-utterances:** send stable speakable clauses to TTS before full reply completes, preserving punctuation, word boundaries, pronunciation and Hindi-English prosody. Tune chunk size empirically, not character-by-character.
9. **Client-side kill switch:** local AudioWorklet/VAD soft duck on credible onset; on confirmation hard gate, generation invalidation, clear audio buffer and cancel server tasks. Continue capturing microphone with pre-roll; distinguish cough/noise/echo/backchannel. Never rely exclusively on remote cancellation.
10. **Conversational floor control:** use existing serial reducer, grants, leases, cancellation tokens, revisions, stale packet rejection, idempotent events and bounded output. AI interruptions are cooperative handoffs initially.
11. **Adaptive rhythm:** immediate short reactions for banter, longer pauses when appropriate, comfortable silence. No artificial fixed sleep in critical path; intentionally paced delivery is tracked separately from processing.
12. **Geographic co-location:** benchmark actual media/inference regions (e.g. Mumbai and Singapore where available) from India; choose minimum end-to-end latency, not just nearest server. Avoid cross-region hops, unnecessary microservices, transcodes and JSON/base64 media in production. Use Opus/WebRTC and small bounded PCM blocks internally.

Additional practical optimizations: avoid blocking I/O in audio callbacks; use bounded queues with cancellation-aware backpressure; isolate CPU-heavy resampling/ASR from event loop; precompute persona embeddings and memory search indexes; use monotonic clocks and trace IDs; tune jitter buffers without causing underruns; profile cold and warm starts separately; disable expensive deep reasoning for routine banter.

### 8.2 Turn detection and speculation

Combine lightweight VAD (Silero or existing local detector), semantic/acoustic endpoint prediction (Pipecat Smart Turn or LiveKit turn detector), partial transcript stability and configurable silence fallback. Train/tune on Hindi, English and code-switching, hesitations, mid-sentence pauses and noisy audio. Fixed silence alone is not sufficient.

Example: “Guys, I have an interview…” -> retrieve interview-related memory; “…with a startup tomorrow…” -> begin candidate draft; “…and I'm nervous” -> revise intent, select persona; after confirmed turn -> validate and play. If user resumes or meaning changes, invalidate. Do not emit guessed responses early. Never speculate irreversible tool actions. Keep a fallback non-speculative pipeline and cap discarded tokens/audio.

### 8.3 Targets and illustrative budgets

All numbers are proposed engineering targets, NOT measured repo performance or guarantees. Define response latency as end of human speech at capture to first meaningful AI audio actually rendered at receiver. Measure first audible reaction separately from first meaningful semantic reply. Do not inflate success by playing filler.

| Metric | Initial target |
|---|---|
| Human-to-AI median meaningful response | <=500 ms (warm) |
| Stretch target for simple predictable turns | 200–300 ms |
| Human speech onset -> AI audible stop | <=100 ms target; validate acoustically |
| AI-to-AI handoff | 100–250 ms when appropriate |
| p95 meaningful response | establish baseline, then aim <=900 ms |
| Stale audio following confirmed stop | zero in deterministic races; acoustic verify |

Illustrative additive remaining-path estimate in ms, assuming successful speculative preparation:
| Stage | Conventional | Predictive |
|---|---:|---:|
| Network/media | 70 | 70 |
| End-of-turn | 400 | 80 |
| Remaining ASR | 150 | 30 |
| Speaker selection | 100 | 10 |
| Remaining LLM | 300 | 50 |
| TTS first audio | 250 | 80 |
| Playback buffer | 50 | 30 |
| Total | 1320 | 350 |

Actual stages overlap and costs vary; derive critical path from traces, not by blindly summing timers. When predictions fail, fall back normally and record miss rate. Separate intentional rhythm from compute: quick acknowledgment 50–150 ms, casual banter 150–300 ms, ordinary dialogue 200–500 ms, serious discussion 400–900 ms as illustrative timing preferences, never mandatory delays.

## 9. Voice provider strategy: free/local first, pluggable cloud

No required paid API. Free cloud tiers can change, expire, throttle, impose data-use conditions or limit concurrent sessions. Open weights may still require expensive GPU/hosting and have licensing restrictions. Verify model IDs, availability, commercial licenses, supported languages, voices, streaming, cancellation, quota and privacy terms before implementing each adapter. Never hard-code unverified pricing or model names.

| Layer | Candidates |
|---|---|
| Media | LiveKit/WebRTC (existing), diagnostic PCM |
| VAD | Existing local detector, Silero VAD |
| Turn detection | Pipecat Smart Turn v3; LiveKit multilingual detector; deterministic fallback |
| ASR | Qwen3-ASR 0.6B or other tested local multilingual ASR; Sarvam optional |
| LLM | Small streaming Qwen/Gemma-class model; local runtime/vLLM where hardware permits; optional low-cost cloud |
| TTS | Maya 2 Native, VoxCPM2 candidate open-weight models; Rumik Silk, Sarvam Bulbul, Cartesia, ElevenLabs optional |
| Native voice | Gemini Live candidate cloud prototype; Moshi as research experiment, subject to language coverage |
| Memory | In-memory initial, PostgreSQL + pgvector optional durable opt-in |
| Observability | OpenTelemetry, Prometheus, Grafana or existing lightweight equivalents |

Provider notes from planning discussion: Gemini Live was suggested for a free-tier native speech-to-speech prototype; Maya 2 Native and VoxCPM2 for local voice candidates; Rumik for expressive Indian conversational voices; Sarvam for Indian-language recognition/synthesis. Gradium may be useful for other languages but Hindi coverage must be confirmed. Cartesia for streaming and cached audio patterns. ElevenLabs for expressive voice experimentation. These are evaluation candidates, not endorsements or current quota guarantees. Earlier proposed Gemini 3.8 Live and Sarvam v4 model labels must be confirmed against current official docs before use. The same applies to Maya/Rumik model IDs and all price/free-tier claims.

Provider adapter capabilities: streaming input/output, partial transcription, final transcription, stable prefixes, code-switching, voice IDs, cancellation, alignment, audio format, reconnect, quota state, region, privacy policy. Use explicit configuration and capability flags. Fallback sequence: local/mock by default; user-selected hosted provider only after explicit consent; on quota failure offer local path or show clear unavailable state. No automatic billable fallback. Keep API keys server-side, never in browser or git.

Benchmark each candidate on real Hinglish, Hindi-only, English-only and additional desired languages: accents, names, casual expressions, interruptions, laughter/prosody, voices for four characters, long sessions, concurrency, first audio, WER/code-switch errors, human ratings and cost per hour. Do not promise sub-500 ms before actual testing.

## 10. Reliability, privacy and observability

- Track user speech start/end, VAD candidate/confirmed, ASR partial/final, endpoint prediction, speaker candidate, LLM first token, stable clause, TTS first byte, first rendered sample, final drain, cancel requested/observed, generation rejection.
- Use monotonic time within a process; calibrate client/server clock offset or measure receiver end-to-end in one clock domain. Audio loopback validates actual audible latency.
- Histograms p50/p95/p99, cold/warm, per-provider/language/region/transport. Track false stops, premature endpoints, missed turns, silence, interruptions, stale packet rejects, dropped/underrun audio, overlap, wrong speaker, prediction hit rate, wasted tokens/compute, call duration and cost.
- Add timeouts, circuit breakers, bounded exponential retry only when safe, backpressure and cancellation propagation. Never replay already-heard speech or canceled generations on reconnect.
- Preserve session isolation, origin/token validation and scoped LiveKit credentials. Use HTTPS/TURN and production authentication before public hosting. No raw content in traces; use synthetic or explicitly consented fixtures.
- Explicit retention and delete/export controls before persistent memory. Encrypt data in transit/at rest where applicable. Document cloud data use and user consent; never send raw audio/private memories without permission.
- Fail closed for uncertain floor ownership and late audio. Maintain local offline fixture mode for deterministic regression tests.

## 11. Implementation milestones and acceptance criteria

P0 = necessary for working low-latency group dialogue; P1 = quality/robustness; P2 = optional social expansion.

### M0 — Baseline validation (P0)
- [ ] Read existing docs/source/tests; establish clean baseline without destructive edits.
- [ ] Run real local LiveKit and browser smoke on unrestricted machine. Calibrate receiver-side playback evidence; measure acoustic interruption and history reconciliation.
- [ ] Keep existing offline tests green; record blockers honestly.

### M1 — Real single-pipeline speech (P0)
- [ ] Add provider interfaces/adapters for streaming ASR, dialogue and TTS with local mock fallback and configuration.
- [ ] Connect microphone to streaming recognition and generate actual responses for four stable persona/voice IDs.
- [ ] Prove Hindi, English and Hinglish basic turns. Do not force mandatory API keys.
- [ ] Stop/leave cancels live providers and receiver playback; unheard clauses never enter shared history.

### M2 — Social engine and group conversation (P0)
- [ ] Implement persona-conditioned speaker scoring, direct addressing, silence, independent opinions and controlled AI-to-AI dialogue.
- [ ] Explicit spectator/ambient mode with bounds and pause; human interruption clears queued invitations.
- [ ] Internal typed AI-to-AI events; only selected persona generates primary audio.
- [ ] Test all 12 directed cross-agent handoffs, same-agent continuity, no forced round-robin, silence and misaddressed names.

### M3 — Predictive latency (P0)
- [ ] Smart endpoint detector and partial transcript stability with fallback.
- [ ] Speculative LLM/TTS, revision-aware invalidation, one candidate initially, bounded audio buffer.
- [ ] Warm connections, incremental clauses, cache short reactions, measure before/after.
- [ ] Local interruption gate and race tests under delayed/reordered packets, provider cancel failure and reconnect.

### M4 — Memory, relationships and rhythm (P1)
- [ ] Shared heard history, per-persona private/scoped memory, inside jokes, editable relationship graph, transparent fictional lore.
- [ ] Fast/deep routing, memory prefetch, prefix cache where supported, compact summaries.
- [ ] Adaptive pauses, nonverbal reactions, stable voices, optional spatial audio and conversation repair.
- [ ] Verify privacy boundaries and memory deletion, no coercion or dependency mechanics.

### M5 — Provider bake-off and resilience (P1)
- [ ] Compare native voice and predictive cascade under identical scenarios.
- [ ] Real tests on Hindi/Hinglish, varied noise/accents, weak network and long calls.
- [ ] Measure p50/p95/p99, interrupt acoustics, wasted speculation, speaker selection and cost; publish reproducible results and failure cases.
- [ ] Quota exhaustion, backpressure, fallback consent, no automatic spend.

### M6 — Social expansion (P2)
- [ ] Private sessions, selectable group size, rituals, games, debates, screen sharing and richer fictional hobbies.
- [ ] Feature flags; do not sacrifice latency, consent, interruption or simplicity.

Definition of done: working code rather than placeholder APIs, reproducible setup, tests covering success and failure, no regressions to floor invariants, honest measured metrics with environment details, explicit documented unverified items. If a provider or environment is blocked, preserve working mocks/local flows and explain how to validate real integration.

## 12. Evaluation matrix

Use synthetic deterministic test fixtures plus consented human recordings. Separate acoustic tests from mocked receipt tests.

| Scenario | Required behavior |
|---|---|
| User interrupts mid-clause | Audible AI stops promptly; old buffered packets rejected; only heard complete clauses committed |
| User pauses mid-sentence | No premature response; speculation canceled/revised safely |
| User changes meaning at last word | No stale guessed reply; revalidate draft |
| Cough, fan, echo, short backchannel | Avoid false hard stop where possible; never miss intentional human interruption |
| User addresses Shin | Shin gets priority, others listen unless appropriate |
| Two agents want to speak | Single primary grant; deterministic arbitration |
| Agent-to-agent banter | Internal text path, bounded handoffs, human priority |
| User mutes in spectator mode | Group may converse within explicit limits; stop works |
| All agents have low relevance | Natural silence |
| Provider slow/down/quota exhausted | Clear fallback or error; no billable surprise, no stuck floor |
| Late media after reconnect | Old incarnation/SID rejected |
| Private memory | Not shared with other personas absent permission |
| Hinglish mid-sentence | Recognition and synthesis preserve meaning, accent and code-switch |
| Long call | Stable voices, bounded context/buffers, controlled cost and memory |

Suggested benchmark workflow: baseline non-speculative -> enable endpoint prediction -> speculative LLM -> speculative TTS -> next-speaker prefetch -> caching -> co-location. Compare each ablation against identical replay corpus. Record sample size, region, hardware, network, model version, warm/cold, errors and quality. Use at least 100 turns per language/path for initial useful percentile estimates and larger samples for reliable tails; report confidence and failure cases. Separate measured results from targets.

Existing commands (verify against repo): python -m ruff check services scripts eval; python -m pytest -q; npm run typecheck; npm test; npm run build; npm run protocol; python eval/wire_smoke.py --start-api; python eval/livekit_smoke.py; python eval/browser_smoke.py --transport livekit. Preserve existing tests; add provider mock, end-to-end, acoustic and load suites as appropriate.

## 13. Research and implementation reference register

These are links discussed during prior research, not a freshly audited systematic review. Verify paper titles, identifiers, language coverage, experimental setups, reported numbers and current API docs before citing externally or basing a hard dependency on them. Research results are not Nakayoshi benchmarks. If an item is inaccessible or mismatched, record that fact and use verified alternatives.

Papers and concepts:
- [Moshi: Speech-Text Foundation Model](https://arxiv.org/abs/2410.00037): continuous/full-duplex speech and low-rate codec; reported model latency around 200 ms in its own setup, not network end-to-end.
- [Endpoint Anticipation](https://arxiv.org/abs/2606.13450): predict endpoint and prepare response; earlier discussion reported ~505 ms reduction with ~28.4% extra speculative computation, verify before quoting.
- [Incremental Processing and Voice Activity Projection](https://aclanthology.org/2025.coling-main.249/): partial recognition and predictive turn-taking.
- [Context-aware preface generation](https://arxiv.org/abs/2607.23204): short contextually appropriate reactions; do not use filler to game metrics.
- [Speculative execution for voice agents](https://arxiv.org/abs/2610.07641): prepare safe read-only work during speech.
- [PredGen](https://arxiv.org/abs/2506.15556): input-time speculation; earlier discussion cited ~2x simulated improvement, verify setting.
- [ModeratorLM](https://arxiv.org/abs/2606.13544): persona-conditioned multiparty participation; earlier discussion cited improvements in precision/recall, confirm reported definitions.
- [MultiTalk](https://arxiv.org/abs/2609.36903): multiparty full-duplex bilingual speech research; English/Chinese focus discussed, verify.
- [MP-Bench](https://arxiv.org/abs/2609.13076): evaluate multiparty comprehension and floor behavior; verify reported results and benchmark scope.

Engineering and provider references:
- [LiveKit turn-taking tuning](https://docs.livekit.io/agents/logic/turns/tuning/): preemptive generation and endpoint tuning.
- [Pipecat Smart Turn](https://github.com/pipecat-ai/smart-turn): local acoustic turn detection candidate; verify Hindi/English model version and inference latency on target CPU.
- [Kyutai Moshi](https://github.com/kyutai-labs/moshi): full-duplex audio and Mimi codec.
- [OpenAI continuous voice interaction article](https://openai.com/index/continuous-voice-interaction-with-gpt-live/): previously discussed reference; verify URL and architecture claims.
- [Gemini Live API](https://ai.google.dev/gemini-api/docs/live), [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing): check current free quota, concurrent sessions and data-use terms.
- [Sarvam docs](https://docs.sarvam.ai/), [Rumik Silk](https://rumik.ai/silk-api), [Maya 2 Native candidate](https://github.com/MayaResearch/maya2-native): verify current availability, license, voice/streaming support.
- [LiveKit latency video](https://www.youtube.com/watch?v=jnedfk5PL2A), [Cartesia audio caching video](https://www.youtube.com/watch?v=emmwYhaKfn0), [LiveKit observability video](https://www.youtube.com/watch?v=KENbu2e7myY): previously surfaced tutorials; validate links and examples before implementing.
- Reddit practitioner discussions suggested partial transcripts/speculation and warned about fixed silence cutoffs; one small self-reported sample cited ~360 ms median over eight turns. Treat anecdotes as hypotheses, not established benchmarks. No reliable X source was established in the prior discussion. Do not invent social citations.

Research priorities: turn-taking on Hinglish data, false endpoint trade-offs, predictive speaker selection, floor fairness, full-duplex vs cascade quality, speculative cost/benefit, acoustic stop latency, long-session stability. Prefer primary papers, official docs and reproducible tests over marketing claims.

## 14. Immediate Codex task

Start with M0 and M1. Inspect the repository and report a concise implementation map (existing modules, gaps, interfaces, tests and validation blockers). Implement the next runnable vertical slice without removing the interruption-first controller. Then progress through M2/M3 with benchmark instrumentation and feature flags. Keep a no-paid-key local runnable fallback. Do not attempt to ship every P2 feature before basic natural five-person conversations work.

The end state is a coherent friend group that listens when the human speaks, can interact autonomously when invited, feels natural in Hindi/English/Hinglish, and is demonstrably fast and interruption-safe.
