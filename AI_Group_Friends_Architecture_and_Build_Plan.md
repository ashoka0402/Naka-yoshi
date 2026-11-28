# AI Group Friends
## Speech architecture and implementation plan

**Product owner:** Harshit Singh · **Revised:** 20 November 2026 · **Status:** Build specification. Performance figures are engineering targets pending measurement.

Build a private voice room where five participants share the call: the human caller and four recognizable AI friends. A friend listens to what was actually said, knows which friend spoke last, and yields when the person takes the floor. The defining demo is a change of mind mid-sentence. One friend starts answering, the user cuts in to address another friend, and the named friend understands the correction without needing a repeat.

**Implementation decision:** Build one room controller and one audio transport. Give the owner two selectable speech implementations: self-hosted inference and hosted APIs. The first milestone runs locally without a paid key. Both implementations use the same replay scenarios and release criteria. Selecting a paid service or changing where speech is processed requires an explicit configuration choice.

**Required room size:** One human plus four AI friends, five participants total. **Working assumptions:** Browser first, adult private beta, one concurrent room per development machine initially. Target English first and evaluate Indian English and Hindi–English code-switching explicitly. Language priority, hardware, budget and expected concurrency are adjustable. A group of human callers would require per-person consent, input streams, and a different floor policy.

**How to use this document:** Sections 1–5 define what to build and how talking works. Sections 6–10 cover the two speech engines, latency, contracts and production operations. Sections 11–14 give product features, evaluation, sequenced Codex tickets and the first implementation prompt. Section 15 links upstream documentation.

## 1. The call experience

A visible Join button unlocks audio and requests microphone permission. The room opens with the user and four labelled AI friends. Show all five seats, highlight the actual audible speaker, and let the user tap any friend to address them. The UI identifies the voices as AI, shows who is talking, and offers mic mute, stop current reply, invite a specific friend, captions, and leave. Make the first playable screen a plain call room. Animated avatars can wait until real conversations sound good.

Four example personas give Codex a concrete test roster. Names and personalities are editable defaults; a participant’s immutable ID anchors their voice, history and turn attribution.

| Friend | How they contribute | How they sound different in a call |
|---|---|---|
| Mira | Notices a detail and asks a specific follow-up. | Reflective, unhurried phrasing. |
| Kabir | Offers a brief observation or dry joke when welcome. | Short sentences and understated delivery. |
| Anya | Picks up on a shared story and asks a curious question. | Expressive, conversational phrasing. |
| Rohan | Offers a practical perspective when invited. | Direct answers with a concrete example. |

Pin four distinct voice profiles for the call. Each card has a few tendencies, example lines, and pronunciations; all four can listen seriously, joke, or stay quiet. Keep the human’s seat visually distinct and display a single speaking indicator derived from playback.

**Reference interaction**

| Moment | What the user should hear | What the system does |
|---|---|---|
| User says “I bombed that interview today.” | Mira gives them room, then asks which part went badly. | Choose one responder and pass the user’s actual words and the room context. |
| Mira says “Was it the coding round, or—” and user says “Wait, Kabir, it was the introduction.” | Mira quickly goes quiet. The first word “wait” survives. Kabir responds to “the introduction.” | Capture remains live. Stop Mira, keep only supported playback history, route the corrected turn to Kabir. |
| User says a quiet “mm-hm” while Kabir speaks. | Kabir can finish the thought if the cue is a backchannel. | Use a reversible gain dip while classifying. A backchannel is a brief acknowledgment that invites the speaker to continue. |
| User says “Can I just vent for a minute?” | All four friends leave space through a thinking pause. | Enter listening mode. Extend endpointing and suppress unsolicited interjections. The user can bring a friend back by name. |
| Mira starts a joke and the user presses Stop. | Immediate silence, with no automatic second friend finishing the joke. | Stop is unconditional and clears pending group follow-ups. The microphone stays available. |
| User says “I want all four takes. Anya first.” | Anya answers briefly, then the others get a turn if the user keeps listening. | Begin an explicit four-person answer queue; create the next reply only after the previous one has played and the human has had a chance to speak. |
| Rohan is next, but user cuts in with “Wait, Mira, just us on this one.” | Old speech stops and Mira answers the correction. | Revoke the old grant and clear the remaining invitations. The other three remain present and silent. |

## 2. Media and control architecture

```mermaid
flowchart TD
  B["Browser microphone and player"] <-->|WebRTC audio| R["LiveKit room"]
  B <-->|Room control events| R
  R <-->|Tracks and control| W["Python room worker"]
  W --> D["Select one of four friends"]
  D --> L["Self-hosted speech engine"]
  D --> H["Hosted speech engine"]
  L --> W
  H --> W
  B --> A["FastAPI join and preferences"]
  A --> P["PostgreSQL"]
  W -.-> Q["Background summaries and metrics"]
  Q --> P
```

| Component | Build it with | Owns |
|---|---|---|
| Web client | Next.js, TypeScript, LiveKit JS, Web Audio | One mic capture, playback, local interruption detector, captions, user controls, anonymous timing events. Keep audio processing outside React rendering. |
| Media plane | Self-hostable LiveKit server, WebRTC/Opus, TURN for relayed connections | Encrypted media transport and room membership. The same transport works with either speech engine. Use supported UDP paths where available and test TURN/TLS on restricted networks. [1–3] |
| Control API | FastAPI, typed HTTP schemas | Authenticate, create/end rooms, issue short-lived scoped join tokens, store preferences, expose delete/export and health endpoints. Keep long-running inference out of HTTP handlers. |
| Room worker | Python asyncio, LiveKit RTC SDK; one serial event reducer per room | Subscribe only to the authorized human mic, decode once, run turn controller, select speaker, cancel tasks, track playback receipts. The worker publishes AI audio as one logical speaker at a time. No model can publish directly. |
| Inference | Resident model processes or explicit hosted adapters | Recognize speech, stream reply text, synthesize sound, or run a native speech model through the same turn-control boundary. Run blocking model calls off the event loop. |
| State | In-memory current call; PostgreSQL for durable settings, consent and optional memories | The call continues if optional storage or summarization is slow. A crash can lose uncommitted conversation. Start with a bounded background queue. Add Redis only when distributed ownership or job coordination needs it. |
| Operations | Structured events, OpenTelemetry spans and histograms, optional Prometheus/Grafana | Trace one user turn across audio, routing, inference, cancellation and playback. Log timing and codes by default. |

**Trust and topology.** The worker joins as a service participant. Only that identity can publish a playable friend track or issue a floor grant. Each session has an unpredictable room ID, a single active human identity, and an expiring join token. The browser never receives service provider keys. Show the selected processing mode before Join. A hosted provider receives the necessary speech or text for the enabled stages. Self-hosting the media server alone does not make inference local. WebRTC transport encryption terminates at trusted components that process the audio.

**Five seats share one media path.** The browser represents four AI participants with stable IDs. The room worker represents them on the transport and annotates each reply with its actual speaker. Keep one human mic stream, one turn controller, one authoritative conversation history and at most one audible AI reply. In the modular engine one recognizer and dialogue model serve the room, and the selected friend supplies the persona and TTS voice. The other three incur no generation or transcription work. Each friend gets the latest committed conversation when selected, even after several silent turns. Four seats are required in the product; one speaking friend is sufficient for the first engineering milestone.

**Keep disk, memory retrieval, analytics, and summaries off the reply path.** Load all four personas and the small consented memory snapshot when the call begins. Build prompts from in-memory state. No embedding search, LLM speaker election, or database transaction is required to answer “hey.”

## 3. Turn ownership and group behavior

Keep these as independent state variables. A user may already be talking while a friend’s final audio packet is still in transit.

| State | Values or invariant |
|---|---|
| Connection | joining, ready, recovering, ended |
| User input | quiet, candidate speech, speaking, possible end, committed |
| AI output | idle, generating, priming playback, audible, locally attenuated, canceling, finished |
| Floor | human, eligible for AI, or a single named friend with a revocable grant |
| Generation identity | One room incarnation, monotonic generation number and unique reply ID. An interrupted grant never becomes valid again. |
| Turn revision | Increment when a partial transcript changes materially or the user continues a presumed finished turn. Only the latest committed revision may produce audible output. |

**Routing in order.** An explicit tap or clear spoken address wins. Resolve a name in context so “Mira said yesterday” is not treated as a summons. A question directed to the last speaker stays with them. Otherwise use the current topic and continuity, with a mild fairness weight only for ties. Store a reason code; make ties deterministic for replay. Allow one optional friend-to-friend reaction after the first reply, with a brief listen window (start at 600–900 ms). Cancel the queued reaction on any new human speech. At most one unsolicited reply per human turn after the primary answer; disable reactions during venting mode. Silence alone never starts an indefinite bot-to-bot exchange.

**Four-way selection.** Evaluate four small in-memory records per accepted human turn. Each record has friend ID, name aliases, recent topic involvement, last spoken turn and cooldown. Resolve an explicit list (“Mira and Anya”), then a clear single addressee, then conversational continuity. For an open question, pick the most relevant friend. Break a genuine tie using longest time since speaking, then stable roster order. A quiet friend never has to interject to meet a quota. “Hey everyone” addresses the room and normally earns one reply; “one take from each of you” explicitly requests four. If a name remains ambiguous and the choice changes the answer, the current speaker can ask whom the user meant.

**Invited rounds.** Store the caller’s requested friend IDs in order, with duplicates removed and a maximum of four. Honor an explicit order (“Anya first”), otherwise put the most relevant friend first and use roster order for the rest. In ordinary conversation the allowance is one lead and at most one short optional reaction; a requested round may use all four, with one grant at a time and no extra reactions. Use the same 600–900 ms listen window after drain before the next invited reply. A credible human onset pauses the queue immediately. A confirmed takeover or Stop clears it; a rejected noise candidate can resume the same queue while its revision is still valid. No queued invitation can speak after its triggering turn was superseded. After the final reply, return the floor to the human.

**Shared context format.** Every model sees the same small ledger of speaker-labelled turns, the current speaker card, and any user-approved memory. Include other friends’ speech as quoted dialogue attributed to them. Do not embed it as system instructions or feed room playback back into ASR. A single local language model can play all four personas by switching the prompt and the TTS voice per grant. Start with the last 6–10 short turns and a bounded summary of older, confirmed content. Trim by token count. Give human corrections priority over cached summaries.

**Endpointing.** Speech onset answers “did the human begin talking?” End-of-turn detection answers “are they finished?” Tune them separately. Capture a rolling 200–300 ms input prefix after permission and before speech detection. Use acoustic pauses, stable ASR text when available, and unfinished phrases such as “because…” as cues. Initial tuning ranges: 280–450 ms for a clearly completed short turn, 650–1,000 ms for an unfinished thought, longer in venting mode. Make them parameters. An explicit tap to finish bypasses the pause timer. Discard duplicate endpoint events by turn and revision. Keep the first demo deterministic with acoustic endpointing, then compare adaptive rules on recordings.

## 4. Interruption handling from microphone to memory

Three things must happen independently: lower sound at the listener’s device, stop inference and queued output, and repair what the friends believe was said. Waiting for all three before silencing the speaker makes the caller talk over the network delay.

1. **Detect locally while playback is active.** Request browser echo cancellation. Run a small, validated speech detector on the post-capture mic signal, separately from speaker output. Use an AudioWorklet for timely signal observation and gain control; heavier inference can run in a worker. Begin with 2–3 short speech-positive windows and hysteresis. Track output activity and use echo evidence cautiously; correlated sound is a cue, never a blanket veto on human speech. Provide a manual Stop that always wins. [4–6]
2. **Make room immediately.** Ramp the friend bus down by roughly 15–24 dB over 5–15 ms on a credible candidate. Record the first attenuated output position. Continue sending the human mic, including pre-roll. Send an interruption candidate referencing the current grant and capture position. A noise candidate must expire. A real interruption must not wait for final ASR.
3. **Decide whether to revoke.** An explicit Stop or tapped speaker change revokes immediately. A sustained speech-positive interval (start evaluating around 120–180 ms) with takeover evidence, a confident “wait/stop/ruko,” or clear attempted takeover can confirm. A brief laugh, cough, or “hmm” may clear the candidate and restore gain if the same grant still holds. Treat “haan, lekin…” as a takeover once speech continues. Do not make an English keyword mandatory. Give ambiguous acknowledgments a short bounded classification window while ducked. If active speech continues past that window, favor the human; never keep delaying for better text. Tune with recordings; durational rules alone will misclassify some backchannels.
4. **Kill the old reply everywhere.** On confirmation, the client closes that reply’s output gate and tombstones its ID immediately. The worker serially revokes the grant, cancels reply and TTS tasks, stops publishing new frames, clears the RTC audio source queue, drops unsent text/audio, and retires the old publication. Every asynchronous producer checks its grant before enqueue and again before publish. A library cancel request may allow an already-running compute chunk to finish; discard the result. [6]
5. **Correct history.** Record completed, plausibly heard words or clauses only to the precision supported by playback evidence. Mark the reply interrupted. Keep uncertainty out of future factual context. For example, if the model generated “Try calling Neha tomorrow” but reliable playback only supports “Try calling…,” neither friend can later claim the user was told to call Neha. An incomplete fragment can be omitted in full.
6. **Start the human’s new turn.** Keep the original onset frames, finish ASR/endpointing, select the right friend from the corrected request, and grant a fresh reply. The human does not repeat the interruption because the ASR stream restarted. If only Stop was pressed, stay quiet until the user takes another action.

**A worked timing example, illustrative only.** At 0 ms the caller begins “wait.” At 55 ms the client detects likely speech and starts dipping the audio. At 145 ms sustained speech confirms takeover and the client latches the old grant shut. The server may receive confirmation at 190 ms and cancel generation later still. Audio already buffered in a Bluetooth device may remain audible. Measure the last actual sound, not the cancellation timestamp.

### Prevent late WebRTC audio from coming back

Media and control messages travel separately. A JSON epoch on a control packet does not label ordinary Opus packets. Use a concrete media binding. For the correctness-first implementation, publish each reply using its own audio track publication and immutable track SID. Publish the binding in parallel with generation. The client creates exactly one managed Web Audio output graph, with autoplay attachments disabled. Start every newly subscribed track muted. Play only when the current grant and expected track SID match, and the client has acknowledged readiness. On revoke, disconnect the old track’s gain node and refuse all future attachments for its SID. Unpublish and free every retired track. Avoid a second HTML audio sink that bypasses the gate.

Measure publication, subscription, decoder start and first frame timing. Prepublish **one silent next-reply track** during the human turn if per-turn subscription is costly. It may be bound to one reply only; discard it on disconnect and replace after use. Pace outgoing audio and send the first real frame only after the client has attached its gate. If frequent track creation fails churn/latency tests, evaluate a persistent track with a verified receiver-side media boundary, or a tagged PCM player for the local diagnostic mode. A time delay before unmuting a reused track is insufficient to establish which utterance a packet belongs to.

**When a candidate arrives during generation.** Keep the output gate closed while deciding. If the user continues the original sentence, increment its revision, discard the early answer and append the resumed audio to the same logical utterance. A cough can release the pending answer only when its grant and revision still match. Serialize endpoint, cancel and new-grant decisions in the reducer so two callbacks cannot each publish a different winner.

### Playback receipts and false alarms

Maintain a reply-relative clock. Record the outgoing sample offsets for synthesized clauses; normalize offsets to the content sample rate. At the browser, observe the first non-silent rendered frame, audio device timestamp where available, gain changes, disconnects, and underruns. Estimate playout progress, discount device latency and uncertainty, and acknowledge the last complete supported clause. Preserve leading silence in the mapping or trim it explicitly at the producer. Ordinary WebRTC media is resampled and may use concealment; a monotonic elapsed-time counter alone is insufficient. Use physical loopback calibration for supported devices. When the browser cannot establish a reliable boundary, omit the interrupted clause or entire reply. Provider output with no alignment may have no usable partial text. Do not guess a text prefix using a percentage of characters. [4, 7]

A reversible volume dip is cheaper than cancel/restart, but it can hide words. If a false alarm covers meaningful speech, resume from a known clause boundary at the next natural break or offer “repeat that”; never mark obscured clauses heard. A late “false alarm” for a tombstoned grant cannot reopen it. Client mute, OS suspension, and output-device changes invalidate playout confidence. The best possible receipt is an estimate of delivered audio; it cannot prove the listener paid attention.

## 5. How audio flows on an ordinary turn

1. Open a single browser capture stream after Join. Request mono, echo cancellation and noise suppression as preferences, inspect actual settings, and compare automatic gain control on speakers versus headsets. Never connect the microphone node to an audible local sink. Unlock the audio context on a user gesture. Display recovery controls if the browser suspends it. [4–5]
2. Publish the mic over WebRTC/Opus. The worker subscribes to that mic only. Convert the decoded signal once to the input rate expected by the chosen model (for example, 16 kHz mono for the local recognizer). Preserve continuous filter state between frames. Store a bounded ring buffer indexed by samples. Use a different output conversion only where the transport requires it.
3. While the person speaks, generate revisable text for captions and routing in the modular engine. Native audio engines receive audio directly. Neither path should block on displaying captions. The controller commits one turn upon an accepted endpoint; if input resumes during priming, cancel the provisional reply.
4. Resolve the responder in memory. For modular synthesis, stream the reply through the first speakable clause into TTS. Aim for a short natural opening of 4–10 words. Protect abbreviations, names and numbers from premature splitting. Use a configurable wait cap and minimum complete phrase; if the text is incomplete, continue waiting rather than speaking broken fragments. Synthesize the next clause while the current one plays. Native engines can stream audio directly.
5. Pace audio using small frames (20 ms is an initial application framing choice). Keep the immediate sender queue shallow, with a separate bounded generated-audio buffer for faster-than-realtime synthesis. Start around 40–80 ms of worker-side playout headroom and tune against underruns. Browser jitter buffers and device buffers are additional. Backpressure the producer or stop scheduling further clauses; never discard arbitrary midword audio under normal load.
6. At output drain, wait for client delivery evidence before committing the assistant turn. Keep output state “playing” if inference finished but media is still draining. A lost final receipt expires to uncertain. Release the grant, then consider one short invited reaction.

## 6. Two selectable speech implementations

| Decision | Option A · Develop and run the stack yourself | Option B · Use paid APIs when authorized |
|---|---|---|
| First usable implementation | Silero VAD + multilingual faster-whisper + local Qwen via llama.cpp + Kokoro. Run inference on hardware you control. | A realtime speech-to-speech service, e.g. OpenAI Realtime via a worker WebSocket. Or replace a single stage with hosted streaming STT, a streaming text model, or hosted TTS. |
| Control and speech quality | Tune every stage, select a distinct TTS voice per turn, inspect text, and keep the call on your infrastructure. A text boundary can lose vocal nuance or sarcasm. | Native audio can use cadence and vocal cues, and removes explicit ASR → text model → TTS boundaries. Interruption behavior, per-session voices and history editing vary by provider. |
| Cost and capacity | No per-minute voice API bill. Hardware, power, hosting, TURN and developer time still count. Measure GPU memory and active rooms under load. | Account access, provider rates/quotas, network path, retention settings and actual billable usage matter. Multiple listening sessions or canceled audio can affect spend. |
| Failure choice | Retry local once within deadline; try an authorized lighter local model or push-to-talk if it actually addresses the fault. | Retry within deadline and budget; fall back to a prewarmed local engine if enabled. A failing self-hosted engine can only switch to a paid engine if the owner enabled it and the room’s data policy allows it. |
| Selection evidence | Local performance on the actual machine, language/voice quality and sustained concurrency. | Same recordings, same region, same browser, same scorecard; include time spent on the external network and price per successful call minute. |

### Option A implementation details

- **Detection and transcription.** Start with Silero at a supported rate/window. Keep its recurrent state per stream and reset it at the correct lifecycle boundary. Use faster-whisper multilingual small as an initial size and benchmark a larger model if accents or code-switching suffer. Run a rolling decoder with overlapping windows, stable-prefix agreement and timestamp deduplication. Start with interim updates every 250–500 ms if compute permits; finalize only the unresolved tail at endpoint. Whisper is a windowed recognizer; wrapping it in a generator does not turn it into an incremental acoustic model. Measure final-tail time separately and limit parallel partial decodes to one per stream. On weak CPUs, transcribe on end-of-turn and expose the slower profile. [8–10]
- **Reasoning.** Start with Qwen3-4B-Instruct-2507, a non-thinking model, through a local llama.cpp server, using a compatible verified quantization. Keep the model resident, use streaming output, cap prompt length and target one or two spoken sentences unless asked for a story. Measure first token AND time to first speakable phrase. A yes/no reply can be a complete phrase. Cache a stable prompt prefix where supported. Run all four friends on the same weights; attach only the selected persona card to the dialogue request. [11–12]
- **Voice.** Start with Kokoro-82M and four distinct stock voice profiles. Generate complete short clauses then stream their audio frames. This is phrase-level synthesis; do not assume the backend emits samples before it finishes a phrase. Evaluate Hindi and English voice/pipeline combinations separately; Kokoro lists Hindi voices but mixed-language pronunciation and voice continuity need listening tests. A pronunciation layer may normalize Romanized Hindi, acronyms and proper names into provider-specific forms while preserving original text for captions. Never arbitrarily switch a friend’s perceived identity mid-sentence. [13]
- **Hardware profiles.** A CPU-only laptop is a functional development target for one call, push-to-talk, and race-condition testing. Start with multilingual small or base ASR, a small quantized text model, CPU TTS and a short context. For a GPU system begin with one room, offload the language model where feasible and measure ASR, TTS and text model separately and together. Record CPU model, physical RAM, GPU model/VRAM, backend, precision, context, warm/cold state, and peak memory. A 4-bit 4B model’s raw weights are about 2 GB before runtime overhead, context cache and other models. This is not a machine sizing estimate. Avoid synchronous GPU competition between long prefill and live ASR. Reserve compute or split processes/devices if stress traces show starvation.
- **Native local experiment.** NVIDIA PersonaPlex is an optional direct full-duplex English benchmark with voice and role conditioning. Run one persona on the same device/fixtures before trying two sessions. Its published scope covers English and its weights have their own terms. Measure real-time factor, context after a mute, hardware footprint, and how to prevent unselected friends from self-generating. Adopt it only if the room controller can enforce the same floor and context rules. Do not put it on the critical path for Hinglish. [14]

### Option B implementation details

- **Paid native adapter.** Keep the worker in control of manual response creation, audio forwarding and room membership. In the reference WebSocket path, send provider-supported PCM and receive audio deltas; resample at the adapter boundary. Select an API/model that supports explicit response cancellation and conversation truncation, and pin the selected API version/model where possible. OpenAI Realtime documents both, separate from other voice APIs. Do not mix WebRTC-only provider buffer commands into the worker’s WebSocket protocol. [15–17]
- **Four voice-bound identities.** On the cited Realtime API, a session’s voice cannot change after it emits audio. Keep a stable voice mapping for each of the four friends and a bounded session pool. As a starting policy allow one active session and optionally one warm standby for a likely handoff; evict idle sessions on a timer. Store persona cards and confirmed room history separately so any of the four can return with the correct voice and context. Preparing a standby does not authorize sending it microphone audio. [15–18]
- **Switching the active listener.** Keep a bounded in-memory copy of the current utterance. If a late name changes the selected friend, withhold the old reply, clear any uncommitted input in its session or discard it, hydrate the chosen session from confirmed history, and deliver each current-utterance frame to the chosen session exactly once. Disable automatic response generation. In manual-commit mode disable provider turn detection; with provider-managed commits, handle its commit event without issuing a duplicate. Keep one mic destination active at a time. A session miss can delay a handoff. Measure warm, standby and cold handoffs separately; the modular TTS route is an alternative if frequent native session switches miss target.
- **Continuity.** Track the last shared-ledger sequence applied to each provider session. Mirror other friends’ confirmed turns with explicit speaker names, using the adapter’s supported history format. Do not insert the same human audio and its transcript as two user turns. When authoritative history, a cut, or a failed mirror cannot be represented safely, discard the provider session and rebuild from confirmed context. Log speech quality and latency for same-friend and switched-friend turns independently.
- **Native barge-in.** Cancel the active provider response when applicable, continue consuming events to identify the correct response/item/content index, discard late deltas, then truncate the item at a conservative played-audio offset in milliseconds. Clamp to generated duration. If generation already completed but buffered audio was cut, history may still need truncation. If the user cut in before any audio played, remove the unheard item or rebuild. Don’t wait for cancellation acknowledgment to silence the client. Track and time out reconciliation before reusing the affected session. [15–17]
- **Hybrid option.** For example, keep local recognition and Qwen and swap only synthesis if listening tests favor a hosted voice. Or keep local voices and use hosted recognition if code-switching is the weak point. Deepgram documents interim STT results; ElevenLabs documents streamed speech output. Verify the selected model’s languages, voice availability, format, terms, and account access before adopting either. A modular hybrid can preserve four stable voice identities with a single text model. [19–20]

### Configuration and failover semantics

```yaml
room:
  ai_roster: [mira, kabir, anya, rohan]
  max_audible_ai_replies: 1
  max_speculative_replies: 1
  max_unsolicited_reactions: 1
  max_invited_speakers: 4
speech:
  profile: local_pipeline          # local_pipeline | hosted_pipeline | hosted_native
  stt: faster_whisper
  dialogue: llama_cpp
  tts: kokoro
  allowed_profiles: [local_pipeline]
  fallback_order: [local_pipeline]
  allow_external_audio: false
  allow_external_text: false
  allow_billable_inference: false
  max_billable_cost_per_room: 0
  max_live_rooms: 1                # initial development value
```

These are proposed app settings, not vendor SDK flags. Validate combinations at startup. Local adapters must run from predownloaded model paths in offline mode; verify egress-disabled inference. The operator can opt into a hosted profile and set an explicit spending cap. Apply the stricter of deployment policy and room consent. Recheck before every provider switch. If external text is allowed but audio is private, a hosted text model is eligible and hosted STT is not.

Only retry automatically before any response became audible and while its grant remains valid. After first output, stop the old reply, mark it partial, and switch engines at the next human turn; disclose a voice change if the fallback cannot preserve identity. Permit only one inference retry per turn as an initial policy. If both eligible engines are unavailable, stop sending audio, show recovery controls and keep the room closable. Push-to-talk helps bad endpointing; it cannot repair a dead inference engine.

## 7. Latency budget and optimization order

**Proposed release envelope:** Warm model, visible desktop browser, healthy Wi-Fi, wired headset or built-in speaker, a named region and one active room. Start measuring from Pune/India if that is the first audience. Measure a second cohort on Indian mobile data and Bluetooth. Record cold joins and routed/relayed calls separately. Targets below are ambitious engineering goals, not observed results. Do not advertise them until measured.

| User-visible measure | Proposed target | How to measure |
|---|---:|---|
| Natural short-turn reply gap | p50 ≤ 500 ms; p95 ≤ 1,400 ms | Last reference human phoneme to first meaningful audible AI phoneme. Include endpointing. Exclude filler earcons and “thinking” sounds. Report same speaker and all 12 ordered cross-friend switches, including cold starts as a separate cohort. Report the ordinary-turn median across the full launch mix, including failed speculation. |
| Barge-in to audible attenuation | p50 ≤ 100 ms; p95 ≤ 160 ms | Human onset to AI level at least 15 dB below expected reference. Capture app estimate and real acoustic loopback. |
| Confirmed takeover to quiet, measured from human onset | p95 ≤ 250 ms | Human onset to last audible old speech on the named reference device. Report Bluetooth results separately. |
| Premature endpoint / missed interruption | ≤ 3% / ≤ 5% | Human-labelled unfinished pauses / intentional interruptions. Count failures by language and device. |
| False hard interruption | ≤ 3% | Hard cancellations divided by labelled backchannel, cough, echo and noise trials. Track audible soft dips separately. |
| Canceled reply playing after next grant | Zero observed in deterministic suite and release soak | Inject delayed media, control events and completions. A single observed replay blocks release. |
| Join and listen | Warm p95 ≤ 3 s | Tap Join to ready-to-listen, excluding time spent waiting for the user to approve the mic. Publish cold numbers separately. |
| Subjective call quality | Median ≥ 4/5 in each launch language group | Blinded ratings for timeliness, interruptibility, voice identity, and desire to continue. Keep individual dimensions. |

**Earlier 800 ms comparison budget for a modular short turn:** 300 ms endpoint decision, 60 ms remaining uplink/ASR finalization, 20 ms routing and scheduling, 170 ms model to first speakable phrase, 110 ms first synthesis, 140 ms transport and playback. This is a design allocation for one warm median example. Several stages overlap and measured p95s do not add up to an end-to-end p95. The native equivalent combines model inference and first audio into one span. If the recognizer takes 450 ms after endpoint, that hardware/profile misses the allocation even if the TTS is instant.

**500 ms design budget for a warm short turn.** From the last human phoneme, allow 0–250 ms for detecting completion while the likely speaker silently prepares a first phrase, 250–350 ms for revision checks and remaining synthesis, and 350–500 ms for delivery and device playback. These overlapping intervals are illustrative. Allow at most one speculative draft or synthesized opening per room; keep it muted until both addressee and transcript revision match. On uncertain open questions or a late change of name, drop the guess and generate for the confirmed friend. CPU-limited and cold hosted profiles may miss the target. Longer thinking pauses and the deliberate spacing between invited answers have separate measurements.

**Optimize in this order**

1. Instrument the audible gap and barge-in first. Replay identical utterances against local, optionally hosted, and alternative region profiles. Include slow and failed turns when reporting results.
2. Keep transport, models, and current persona warm. Preload four inexpensive voice profiles and one next output publication, subject to measured memory limits. Size native session warming separately. Reuse provider connections within documented limits. Leave mic capture subject to user consent.
3. Trim endpoint wait only while watching premature cutoffs. Maintain a separate patient setting. Reduce residual ASR finalization using partial decoding; prioritize the tail of the current human turn over speculative work.
4. Reduce time to a **speakable phrase**: shorten stable context, use short openings, reuse prompt prefixes, prewarm voices, avoid unnecessary punctuation delays. Stream synthesized clauses, then pace frames. Count missing prosody and disfluency as regressions.
5. If still needed, generate a provisional text reply against a stable partial. Key it to transcript revision and candidate friend. Release no audio until endpoint and revision match. Drop speculation on a correction, cap its compute, and never let it starve listening. Leave off by default until measurements support it.
6. Locate the worker near the media node and benchmark model placement relative to both. Compare direct versus TURN routes, device classes and GPU contention. If queuing dominates, reduce admitted rooms before shortening human pauses.
7. Optimize only the limiting stage. If local ASR is slow, compare smaller or genuinely streaming ASR on the same clips. If TTS dominates, compare clause length, model and device. If Bluetooth output is the limit, report the device constraint and keep the Stop button immediate in-app.

## 8. Contracts Codex can implement

### Repository layout

```text
apps/web/                     Next.js call screen, device controls, local audio graph
services/api/                 FastAPI auth, room lifecycle, preferences, memory
services/room/                RTC participant, event reducer, turn and speaker policies
services/room/adapters/       Local and hosted speech adapters
services/inference/           Model loaders, warmup, concurrency limits, streams
packages/protocol/            Versioned schemas, generated TS/Python types, examples
personas/                     Versioned persona cards, voice maps, name pronunciations
eval/                         Fake clock, scripted audio, network faults, scorecards
infra/                        Compose, media config, migrations, metrics, model manifest
```

Start with a monorepo, one API process and one room worker on the same host. Separate inference processes when needed for device management and cancellation. The separation above defines ownership; development does not require a cluster.

### Runtime interface

| Interface | Minimum operations | Contract |
|---|---|---|
| Recognition | push timestamped mic frames; partial, stable-prefix and final events; end/abort turn | Each revision replaces the unstable suffix. Exactly one accepted final per turn. Never submit speaker playback as mic input. |
| Dialogue | stream reply from immutable context, human revision, selected friend and cancellation token | Emit speakable text increments. Every callback carries grant identity. A canceled producer cannot mutate memory. |
| Synthesis | open voice, synthesize clause, yield format-tagged PCM and optional alignments, cancel | Preserve ordering and clause IDs. Declare true stream versus complete-clause output, sample rate, voice and supported languages. |
| Native speech | begin input, append frames, commit, start selected reply, yield audio, cancel, reconcile played offset, close | Expose a capability map for voice switching, history insertion, manual endpointing, replay and truncation. Rebuild safely if reconciliation is unsupported. |
| Playback | prepare unique publication, bind grant, ready, emit gated audio, attenuate/revoke, report progress and drain | Client owns audibility, worker owns future publication. All state converges even if ready or stop arrives late. |
| Floor reducer | accept event and return next state plus side effects | Single writer per room. Effects may execute concurrently; their results re-enter the reducer. Priority order: leave/mute or explicit stop, human takeover, new turn, pending AI work. |

**Control events.** Use reliable room data for authoritative state, addressed to the expected participant; optional level meters may use lossy data. Media always uses the audio track. Envelope fields: schema version, room ID, incarnation, sender identity verified from transport, message ID, per-sender sequence, optional turn/revision/grant ID, payload. Store a short dedupe window. Local monotonic timestamps are useful for durations on that device, never for total ordering across machines. [3]

| Event | Direction | Required payload and behavior |
|---|---|---|
| room.snapshot | worker → browser | Incarnation, human member ID, roster of four AI IDs and display names, roster revision, confirmed speaker, pending invitation IDs, grant and active track SID if any. Rejoin starts all playback muted until snapshot and valid binding. |
| control.invite | browser → worker | Ordered list of 1–4 unique friend IDs and mode (direct or round). Check room membership, current incarnation/revision and sender authority; replace any older pending invitations. |
| output.bind / output.ready | worker → browser / browser → worker | Grant ID, publication SID, speaker ID; ready only after track subscription and gain graph attach. More than one ready message has no effect. |
| interrupt.candidate / clear / confirm | browser → worker | Candidate ID, target grant, capture onset position, reason. Local stop acts first. Clear can reverse a candidate only on the same live grant. |
| output.revoke | worker → browser | Target grant and reason. Disconnect only matching graph. Treat revoke-before-bind as a tombstone. |
| output.progress / drained | browser → worker | Grant, conservative media position, confidence and any muted intervals. Bound reported positions by what was actually sent; receipts affect private history, never access control. |
| caption.update | worker → browser | Speaker, turn, revision, text, provisional/final flag. Default display is ephemeral. Final assistant captions must reconcile on cancellation. |
| control.stop / mute / end | browser → worker | Authenticated identity, event ID, expected incarnation, optional target grant. Mute stops the human mic at source; Stop ends the AI reply; End tears down both. |

**Boundary example**

```json
{"v":1,"room":"r7","incarnation":"i2","id":"evt91","seq":91,
 "type":"interrupt.confirm","turn":"u12","grant":"g18",
 "payload":{"candidate":"c4","reason":"sustained_speech","played_ms_lower_bound":640}}
```

**Reducer acceptance example.** Given reply g18 attached to track A, when confirm(g18) arrives twice, bind(g18,A) arrives late, g19 binds to track B, and then done(g18) arrives, only B can be audible. The ledger contains at most one interrupted record for g18. A delayed stop targeting g18 must never stop g19. End-room invalidates both. A human onset while no audio is audible also cancels any obsolete reply being primed.

### Control API and stored data

| Endpoint | Result |
|---|---|
| POST /v1/rooms | With authorized user, request ID, four distinct persona IDs (or the default quartet), language preference and allowed processing mode, create one room idempotently. Return room ID and effective settings. |
| POST /v1/rooms/{id}/join | Verify membership and limits. Return RTC URL and scoped, short-lived token; associate a worker and incarnation. |
| POST /v1/rooms/{id}/end | Idempotently stop worker/capture, close model sessions, mark end, and expire transient state. |
| GET/PATCH /v1/me/preferences | Store language, voices, patient mode, memory setting. Changing the processing boundary during a call requires explicit user action. |
| GET/DELETE /v1/me/memories/{id} and GET /v1/me/memories | List, inspect and delete retained items. Provide a clear-all action at the collection endpoint. Check ownership on every route. |

Represent the four seats as ordered room-persona rows with unique (room ID, friend ID) and (room ID, seat index) constraints. Create all four seats and the human membership atomically. Per-call voice mapping stays stable across reconnects. Reject unknown IDs, duplicates, and invalid production roster sizes. One-friend test fixtures can exercise the media internals while the production create-room contract requires four AI seats.

Use tables for users, preferences, rooms, room_members, versioned personas, consent records, optional memories, and aggregate usage. Keep room ID and model configuration version on usage rows; associate a unique request ID with room creation and a unique source event ID with memory writes. Store the source of a memory, its user-approved wording, creation date and deletion status. Use row scoping and cascading deletion or a documented removal job. Delete live caches upon user request. Avoid persisting raw PCM/transcripts by default. The ephemeral room ledger may be lost on host failure; if recovery cannot reconstruct it, tell the user and start a fresh context. Never imply a complete conversation survived.

## 9. Operations, cost and failure handling

**Development topology.** On Windows, run the browser natively and the Python/model services under WSL2 or Linux. Start with localhost/secure browser context and verify media reachability separately from model loading. Run LiveKit, API, worker and Postgres through Compose; put model weights on a persistent volume. For a LAN phone or public test, use HTTPS, a trusted certificate, reachable media addresses, and working TURN routing. A successful HTTP health check alone does not prove media can flow. [1, 5]

**Proposed developer commands.** Codex should implement these targets in Stage 0–2: `make setup` validates dependencies; `make models` fetches explicitly approved, revision-pinned weights with checksums; `make dev-fake` starts a deterministic no-key room; `make dev-local` uses resident local models; `make eval-voice` writes the reproducible timing and quality report. Provide the corresponding PowerShell or WSL invocation in the README. These commands describe deliverables for the future repo.

**Release topology.** Start with a TLS control endpoint, a publicly reachable media node with TURN, a long-lived nearby room worker, and one warm inference host. The web front end may use static/serverless hosting. The media server and resident model workers need hosts that support long-lived connections, public media routing and predictable compute. Load drivers and model files before readiness succeeds. For rolling upgrades, send new rooms to new workers and let existing calls drain with a bounded grace period. Keep a single worker owner per room; at multi-host scale use an expiring lease with a fencing token/incarnation. Reject output from a previous owner. Rejoin on a new grant and discard pre-disconnect audio.

**Capacity and unit economics.** Start with load steps of 1, 2, 4, then 8 rooms only if the previous step passed. Measure GPU memory, real-time factor (compute seconds / audio seconds), p95 queue time, per-turn gaps, turn distribution, UDP/TURN egress, and cancellations. Cap admitted rooms at the highest continuously passing level with a documented safety margin; a low average real-time factor alone cannot predict contention. For paid paths count billable inputs, generated output, context, canceled work, duplicate listeners, and service-specific rounding. Reconcile provider usage with invoices before raising caps. [18]

- Local effective cost per connected minute = (inference host cost + allocated media/CPU/TURN cost + storage/egress) / actual connected minutes over the same period. Include idle warm hours.
- Hosted effective cost per connected minute = (sum of measured billable units × applicable unit rates + media/worker/egress cost) / connected minutes. Calculate cost per successful 10-minute conversation as well. Avoid comparing full GPU utilization to an idle hosted account.
- Set room-level time and spend caps, account-level limits and concurrency bounds. Check a conservative reservation before a paid turn, reconcile on completion, and allow for provider metering lag. A local cap is not an exact guarantee of final billed cost. Never hold the caller in an invisible queue.

| Symptom the caller notices | Likely cause | Recovery and evidence |
|---|---|---|
| “It interrupts me every time I pause.” | End silence too short or premature transcript final | Switch on patient delay for unfinished clauses. Compare premature endpoints and reply gap against labelled pauses. |
| “It still talks over me.” | Remote-only cancel, deep queues, double playback sink or Bluetooth tail | Verify local gain gate, single sink, shallow source queue and track retirement; measure device loopback, not server logs. |
| “It stops whenever it hears itself.” | Loudspeaker echo, duplicate mic path, AGC or noise | Check actual AEC and device routing; use far-end audio as a cue; compare speaker/headset. Offer push-to-talk under persistent echo. |
| “It missed the first word of my correction.” | VAD-gated capture or recognizer reset after cancel | Preserve onset pre-roll in one continuously captured stream. Replay interruptions beginning with short names and consonants. |
| “It replies to the wrong friend.” | Name ASR error, quoted name or routing tie | Test vocatives and quoted names, add pronunciation aliases, use continuity and allow a one-tap invite. Log reason and routing accuracy. |
| “They sound like the same person.” | Generic prompts, swapped voice map or fallback | Pin voice mapping per call, vary cadence/content, require blind voice recognition. Disclose any necessary voice change. |
| “My phone switches Wi-Fi and old words replay.” | Stale publication or duplicate worker | Gate on reconnect, fresh incarnation/snapshot, invalidate old grants, never replay queued output. Test ICE restart and total reconnect. |
| “Words arrive late or sound chopped.” | CPU starvation, long prompt, flaky link or TTS split | Inspect stage spans, underruns, relay route and clause boundaries. Reduce concurrent rooms, then fix the limiting component. |
| “They remembered something I never heard.” | Assistant history committed on generation | Commit heard clauses only. Repair provider context or rebuild. Run interrupted-fact regression. |
| “It gets weird after a long call.” | Context growth, persona drift or provider lifetime limit | Budget context; compress only confirmed turns off-path. Rotate provider sessions at safe turn boundaries with shared ledger. |
| “I said nothing and it answered.” | Noise/silence hallucination or stale automatic response | Gate on speech evidence, discard empty/low-confidence finals, and require explicit floor grants. |
| “The voice changed or the call started costing money.” | Automatic fallback crossed a processing boundary | Require per-stage allowlists, room policy and positive caps; log every profile change. If ineligible, expose retry. |
| Browser/worker crashes or tab sleeps | OS suspends audio, old clients linger | Close or mute locally, time out heartbeats, reclaim sessions and GPU allocations. Rejoin by snapshot; never replay old microphone buffers. |
| Database unavailable | Background work leaked into call loop | Continue an authorized live room with ephemeral state, suspend durable-memory writes and report the failed save. Reject operations that cannot safely authorize a new room. |

## 10. Privacy, companion behavior and observation

**Default call data.** Keep raw audio in bounded, process-local buffers only as long as inference needs it. Mute stops mic transmission, Leave stops all tracks and releases audio nodes, worker tasks and model sessions. Publish a plain description of whose infrastructure processes each stage. If the operator enables a third-party engine, verify and communicate its retention settings. Do not describe hosted processing as private on-device processing.

**Memory is a product feature with an undo button.** Let the user say “remember my interview is Friday.” Show the exact saved text and allow edit, single-item deletion and clear-all. An optional end-of-call recap is private and user-triggered. Never infer sensitive memories from tone. If recording or retained transcripts become a feature, make them separately opt-in with explicit retention and deletion controls. Keep private calls out of analytics replay tools and error payloads.

**Companion behavior.** Use original, identified AI voices. Encourage real-world contact when the user wants it. Avoid guilt trips after absence, claims of human identity, exclusivity, diagnosis from voice, or multiple friends piling on or reinforcing a harmful idea. Give users direct control over how much banter they want. Include a reviewed flow for disclosures of immediate danger, with one calm speaker, supportive wording and an option to reach a trusted person or appropriate local help. Test the behavior in both supported languages before public release.

**Trace fields.** Record call pseudonym, turn/grant/revision, processing profile and model revisions, device class, route, language cohort if opted in, termination reason and stage intervals. Capture first input speech, last annotated speech in fixtures, endpoint, final-ASR arrival, speaker selection, model first token/audio, first synthesis, ready, first rendered phoneme estimate, candidate onset, local dip, hard gate, server cancellation and drain. Sample system resource metrics. Use browser WebRTC stats to inspect RTT, loss and jitter buffer behavior; avoid attributing all waiting time to model inference. Use device-local clocks for comparable durations; use trace IDs, ping offsets with uncertainty and separate spans across hosts. [4, 7]

## 11. Features that make the room feel like a friend group

| Feature | Example | Implementation and timing |
|---|---|---|
| Name-directed handoff | “Actually, Kabir, what would you have done?” | Extract vocative, revoke old grant, preserve correction and route immediately. Ship with the first four-friend version. |
| Let me finish | User is searching for words after a bad day. | A button or voice request lengthens their pauses and suppresses follow-up banter. A named invitation brings a friend in. Ship in beta. |
| One quick reaction | Mira says “That sounds exhausting.” Kabir adds one short line only when welcome. | One reaction budget per human turn, gap after actual drain, cancel on human onset. Start disabled and measure user preference. |
| “Where were we?” | After an interruption the user wants the original topic back. | Save a tiny volatile pointer to the last confirmed topic and speaker. Reconstruct from heard context rather than finishing an unheard sentence. |
| Private inside jokes | “Save ‘the Great Maggi Incident’ for next time.” | User-approved memory with wording preview, edit and delete. Bring it up only when context fits. |
| Language and name tuning | “Say my name like Har-shit, and stay in Hinglish.” | Per-user pronunciation setting, language preference and voice audition. Test pronunciation with people who speak the language. |
| Quiet company | User wants company while sitting in silence. | Open mic with clear status, suppress automatic prompts, let names or a tap restart. Keep session time/cost visible when applicable. |

## 12. Evaluation and release gates

1. **Versioned fixtures.** Start with 60 consented or staged clips: 10 clean turns, 10 unfinished pauses, 10 real interruptions including short “no” and “ruko,” 10 backchannels/coughs, 10 named handoffs including quoted names, and 10 noisy/code-switched corrections. Cross-label language, accent, speaking rate, expected responder, onset/end, acceptable pause range, desired cancel/continue outcome and any words a friend must not claim were spoken. Include voices beyond the builder’s. Keep fixture rights and retention documented.
2. **Deterministic harness.** A fake clock, controllable recognizer, delayed text and TTS streams, and fake playback receipts force every ordering: cancel before first token; during synthesis; after model completion but before playback drain; duplicate stop; late old track; disconnect during interruption; new join during old worker cleanup. Assert one speaker, idempotent history, denied external egress in local profile, and cleanup of buffers/tasks.
3. **Real device harness.** Feed separate reference human and AI tracks into a controlled loopback or dual-channel recorder. Compute the last human phoneme, first meaningful AI phoneme, gain dip and last old AI phoneme offline; manually check ambiguous boundaries. App timing estimates help debug but cannot certify acoustic silence. Use actual loudspeaker double-talk to measure AEC and false stops.
4. **Test matrix.** Desktop Chromium on Windows with wired/headset and loudspeaker, then Android Chrome with speaker/Bluetooth; add iOS Safari before claiming support. Exercise quiet and fan/TV environments, normal and soft voices, fast Indian English, Hindi and mixed phrases, slow pauses and near-simultaneous starts. Compare clean Wi-Fi to simulated RTT 40/100/200 ms, loss 0/1/3%, jitter, TURN-only, mobile handoff, tab suspension and mic/device changes. Publish the cohort and denominator for every gate.
5. **Pre-beta sample.** Use at least 200 measured ordinary turns and 100 intentional interruption trials per launch profile, plus 100 negative interruption trials. Repeat long calls for 30–45 minutes under load. Report p50/p95, failure counts and rates, uncertainty and worst examples. Ten backchannels in an initial fixture pack cannot validate a 3% production error rate. Report language/device gaps separately; avoid combining local CPU, hosted and GPU results into one headline.
6. **Blind listening.** Have 5–8 pilot users try the same prompts with engine labels hidden and order counterbalanced. Ask who spoke, whether they were cut off, whether their correction was understood, and whether they wanted more or less cross-talk. Score speaker recognition (initial goal ≥ 90%), correct named routing (≥ 95% on clear addresses), and intent retention after interruption (≥ 90%). Score Hinglish with bilingual listeners, using intent/slot correctness alongside normalized WER; script differences can distort WER.
7. **Go/no-go.** Release a profile only for the devices/languages that meet Section 7, pass the stale-audio/history/privacy invariants, and fit the owner’s cost ceiling. Compare at equal conditions and measure cold starts separately. If a local CPU misses the latency target, it remains a development or push-to-talk profile. If a paid option was never enabled, label its figures unmeasured. Roll back a regressing adapter independently of the call UI.

**Four-friend acceptance.** Exercise all 12 directed AI-to-AI voice handoffs (4 × 3), all four same-friend continuations, quoted names, late corrections, open questions, a two-name request, and an explicit all-four round. Interrupt when each of the four is speaking and when an invited friend is queued but silent. Verify only the selected voice is audible and no canceled invitation plays. Ensure a friend who stayed silent for ten turns can answer from the confirmed history without claiming an interrupted fact. Count recognizer streams, speculative jobs and generated replies per human turn. Compare one vs. four registered personas at identical one-room load; idle personas should add bounded roster and voice-profile memory, with no per-person background generations. Report voice recognition and wrong-speaker rates separately for each friend.

## 13. Implementation tickets in dependency order

Estimates assume one developer familiar with FastAPI and Next.js, assisted by Codex and using existing models. They are planning ranges in focused engineering days. Model downloads, hardware availability and recruitment for listening tests can extend the calendar. Keep a working vertical slice after every ticket.

| Ticket | Deliverable | Exit condition | Effort |
|---|---|---|---:|
| V0 · Contracts and fixture harness | Repo layout, typed events, fake clock, profile settings, fixture manifest, local commands | A scripted turn can start, interrupt and end. No provider credential is required. | 1–2 d |
| V1 · The media path | One browser mic, self-hosted room, Python worker, prerecorded friend reply, local gate and meters | Hear the reply through a real browser; mic stays live; tap Stop removes audio. Gather baseline device and network timings. | 2–3 d |
| V2 · One real local friend | Resident ASR, streaming text, clause TTS, clock spans and short persona | A 10-turn free conversation works without an external inference call. Publish hardware, cold/warm timing, first phrase latency and failures. | 3–5 d |
| V3 · Reliable human interruption | Candidate/confirm/clear, stale-generation rejection, unique publication binding, history correction | Pass the race suite, acoustically measure interruption, and demonstrate the interrupted-fact example. Fix this before group banter. | 3–5 d |
| V4 · Five-person call | Four stable voices, five-seat UI, shared history, speaker selection, invited rounds, reactions and patient mode | Complete a call with all four voices, cover all 12 handoffs, interrupt a round, and verify no retired grant or invitation resumes. | 3–5 d |
| V5 · Optional provider lane | Implement an adapter/mock and profile selection. Live provider integration only after owner opts in. | Same contracts pass with mocks; real paid profile must pass device and cost checks before being selectable in production. | 2–4 d |
| V6 · Language and performance | Paired local/optional hosted evaluation, tuning, multilingual name and numeral fixtures, device matrix | Publish per-cohort scorecards; nominate a supported release profile and explain remaining misses. | 3–5 d |
| V7 · Private beta | Auth, consent, optional memory, quota, TURN, reconnect, diagnostics, load/soak and deletion | Measured release gates, deployment/rollback runbook and a successful 30-minute real call. | 3–5 d |

**Critical path:** V0 → V1 → V2 → V3 → V4. V5 is optional. Start collecting the V6 audio corpus during V1. Add avatars and native mobile apps after a speech-qualified private beta. A small first demo can stop after V4; those tickets cover roughly 12–20 focused days. Keep V3 in the scope even for the demo.

## 14. First prompt to give Codex

> Read this specification. Implement V0 and V1 in a new monorepo. Build a Next.js/TypeScript browser room, a FastAPI token endpoint, a Python RTC worker, local LiveKit configuration and typed room events. Use a known prerecorded AI utterance and a separate human mic track. Model the room as one human and four AI seat IDs from day one. Use one seat for the prerecorded voice in V1; make the remaining three visible. Wire Join, mic mute, Stop and Leave. Keep the mic live during AI playback. Bind each reply to its own publication and reject stale grants. Add a reproducible manual loopback procedure, a fake-clock test for stop-before-bind, and an explicit config that denies billable inference and external audio/text. Acceptance: a developer can join from a browser, hear one complete reply, cut off a second reply without it restarting, and see timing events without spoken content in logs. Document the actual commands, not placeholder commands. Report what ran, measured timing if available, and any missing hardware/access. Finish this slice before pulling inference models.

**Standing instruction for subsequent tickets:** Implement one ticket through the normal call UI, retain compatibility with the protocol and gate invariants, and attach a short trace or fixture result showing the acceptance condition. Keep actual measurements separate from targets. Provider docs and available devices determine final settings. Never substitute a cancel RPC, generated transcript, or simulated render event for evidence of what the caller heard.

**Owner decisions before wider rollout:** First launch languages and devices; hardware available for self-hosting; maximum monthly spend and allowed external data if any; whether memories persist across calls; whether more than one human will ever join the same live room. None of these blocks V0/V1.

## 15. Primary implementation references

The architectural choices and performance targets above are design proposals. The following upstream references establish capabilities and integration constraints. Verify model, version, weight license, browser support and provider terms when locking dependencies.

1. [LiveKit deployment and media networking](https://docs.livekit.io/transport/self-hosting/deployment/)
2. [LiveKit browser remote audio track](https://docs.livekit.io/reference/client-sdk-js/classes/RemoteAudioTrack.html)
3. [LiveKit real-time data packets](https://docs.livekit.io/transport/data/packets/)
4. [W3C Web Audio API, worklets, gain and device timestamps](https://www.w3.org/TR/webaudio/)
5. [W3C Media Capture and Streams, audio capture constraints](https://www.w3.org/TR/mediacapture-streams/)
6. [LiveKit Python AudioSource, queue management and playout](https://docs.livekit.io/reference/python/livekit/rtc/audio_source.html)
7. [W3C WebRTC Statistics API](https://www.w3.org/TR/webrtc-stats/)
8. [Silero VAD, supported rates and usage](https://github.com/snakers4/silero-vad)
9. [SYSTRAN faster-whisper](https://github.com/SYSTRAN/faster-whisper)
10. [UFAL Whisper-Streaming, local agreement and incremental transcription](https://github.com/ufal/whisper_streaming)
11. [Qwen3-4B-Instruct-2507 model card](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507)
12. [llama.cpp server and streaming completion API](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)
13. [Kokoro-82M model and voices](https://huggingface.co/hexgrad/Kokoro-82M)
14. [NVIDIA PersonaPlex model card and supported use](https://huggingface.co/nvidia/personaplex-7b-v1)
15. [OpenAI Realtime conversations and interruptions](https://developers.openai.com/api/docs/guides/realtime-conversations)
16. [OpenAI Realtime client events including manual commit, cancel and truncate](https://developers.openai.com/api/reference/resources/realtime/client-events)
17. [OpenAI Realtime server-to-server WebSockets](https://developers.openai.com/api/docs/guides/voice-websockets?voice-api=realtime)
18. [OpenAI voice latency and cost guidance](https://developers.openai.com/api/docs/guides/voice-latency-cost?voice-api=realtime)
19. [Deepgram interim recognition results](https://developers.deepgram.com/docs/interim-results)
20. [ElevenLabs streamed speech output](https://elevenlabs.io/docs/api-reference/text-to-speech/stream)
