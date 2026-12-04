# Nakayoshi

**Drop into a voice call with four AI friends. Talk to one, start a group conversation, or listen while they talk among themselves.**

Nakayoshi is a companionship project about the feel of a real group call. Kaito, Shin, Yuki, and Sakura each have their own persona and voice. The goal is natural conversation in English, Hindi, and Hinglish, including code-switching. That language experience is a design goal, not a validated result.

[Run locally](#run-locally) · [Try the interruption demo](#try-the-hard-cases) · [Set up local AI](#optional-experimental-local-ai-profile) · [Deploy with HTTPS](#self-hosted-https-deployment)

![Illustrated Nakayoshi call flow: Kaito speaks, you interrupt, then Shin and Yuki take turns.](docs/media/nakayoshi-call-flow.gif)

## What you can try today

| Mode | What it does | What to know |
| --- | --- | --- |
| **Diagnostic PCM** | Play four prerecorded test voices, try typed routing, and interrupt a reply with your mic or the Stop button. | Default and quickest to try. Microphone speech is not transcribed in this mode. |
| **Local AI conversation** | Run local speech recognition, dialogue, and synthesis. Talk to a friend, start a group topic, or listen in Spectator mode. | Experimental; requires model weights you provide and uses PCM. Hindi and Hinglish quality and live acoustic latency have not been verified. |
| **WebRTC · local LiveKit** | Try the fixture voices over WebRTC on one machine. | Requires LiveKit Server and the full four-friend roster. Receiver-side playback evidence is uncalibrated. |

## What makes the call work

- **One voice at a time.** A turn controller gives one friend permission to speak, so replies do not talk over each other.
- **You can interrupt.** Speaking or hitting Stop cuts off the active reply. Late audio from the canceled turn is rejected instead of playing after the interruption.
- **Unheard words stay out of the conversation.** A generated line does not become shared context just because a model produced it. The room only keeps complete clauses supported by playback evidence.
- **Room memory is temporary.** Clearing the room or leaving resets the conversation. No persistent conversation database is required.

The prototype uses a Next.js call room and a FastAPI worker. Version **0.2.0** adds the local LiveKit/WebRTC adapter to the existing interruption controller. There is no hosted inference integration or measured 500 ms conversational reply claim.

## Self-hosted HTTPS deployment

See [deployment instructions](docs/deployment.md) for the Docker Compose gateway,
owner authentication, TLS, internal network and optional local model image.
The original loopback-only development workflow remains available.

## Run locally

Use Python 3.11+ and Node.js 22.9+ on Windows, macOS, or Linux. The generated
speech WAVs are included. No FFmpeg, model download, GPU, Docker, account, or
paid API key is needed to run them.

From the project root:

```sh
python -m venv .venv
```

Activate it on macOS/Linux/WSL:

```sh
source .venv/bin/activate
```

Or on Windows PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
```

Then, on either platform:

```sh
python -m pip install -e ".[dev]"
npm ci
python scripts/dev.py
```

Open **http://127.0.0.1:3000** in desktop Chromium/Chrome. Allow the microphone
and use headphones for the initial test. Ctrl+C stops the API and web processes.
The launch script binds both to loopback. One browser room is admitted at once.

If you prefer two terminals, run these from the project root:

```sh
python -m uvicorn services.api.app:app --host 127.0.0.1 --port 8000 --no-access-log
npm run dev
```

## Optional experimental local AI profile

Install the optional dependencies with `python -m pip install -e ".[dev,local]"`.
Separately obtain a local multilingual faster-whisper CTranslate2 directory,
an instruct GGUF with a compatible chat template, and four Piper ONNX voices
with their adjacent ONNX JSON configs. Choose voices whose language supports
the intended conversation; Hindi/English switching is not validated.

Export the six `NAKAYOSHI_*` model paths shown in `.env.example` in the API
process environment (the example file is not automatically loaded). Start
the app normally and select **Local AI conversation** before joining.
Only diagnostic PCM transport is enabled for this profile. The first inference
loads models into process memory; subsequent turns reuse them. Set
`NAKAYOSHI_PREWARM=1` in the API process environment to load all models before
server startup completes. Missing weights or dependencies fail startup rather
than silently switching to fixtures. Typed input
and confirmed microphone speech followed by 500–800 ms of quiet can trigger
a reply. An adaptive energy threshold learns low-level idle noise. One early
recognition job starts at 240 ms of quiet; a resumed voice invalidates it and
extends the final endpoint. A successful early transcript is reused only after
the final endpoint, never spoken or committed speculatively. Empty/failed early
recognition falls back to a full utterance. This is an experimental heuristic,
not a validated VAD or partial-transcript stability model. When early recognition
finishes before the final endpoint, the runtime starts one private LLM/TTS
stream. It can retain one queued sentence and never sends audio, captions or
grants before the final endpoint. Adoption requires an exact match of the
committed context, revision and selected speaker. Resumed speech, Stop, Mute,
Leave or a new turn invalidates the candidate; if it fails before yielding any
audio, ordinary streaming is retried. Native calls may still take time to exit.
Use headphones. Missing models or inference errors never fall back to paid APIs.

The model receives only the bounded shared ledger. A single native inference
slot prevents overlapping model jobs; cancellation fences stale results but
cannot immediately interrupt a running native call. LLM tokens are streamed
into complete sentences (including Hindi danda boundaries), and each sentence
is synthesized separately. A bounded one-item handoff queue allows the next
sentence to be generated during playback. Stop/Leave closes the stream and
discards pending sentences; the native inference slot remains occupied until
the worker exits. Only complete independently synthesized sentences supported
by playback receipts enter the ledger. Model availability, native dependencies, real voice quality,
accent handling, and latency have not been verified in this environment.

### Validate actual local inference

With the local dependencies and six model paths configured, run:

```sh
python eval/local_inference_smoke.py
```

This runs real recognition on original recorded English fixture speech,
checks word error rate, generates a real dialogue response and synthesizes
audio for each of the four personas. It exits nonzero on missing dependencies,
missing weights, inference errors or failed checks and writes a fresh report
to `artifacts/local-inference-smoke.json`. It reports model warmup, recognition,
first synthesized sentence, combined dialogue/synthesis wall time and generated
audio duration; these are
not live microphone or end-to-end acoustic latency measurements. It does not
validate subjective voice quality or cancellation inside native calls.
Hosted CI does not execute this runner without model weights.

### Hindi and Hinglish reference evaluation

Use consented, manually transcribed recordings in 24 kHz mono PCM16 WAV,
up to 20 seconds each. Create a JSON list with at least one Hindi and one
code-switched recording; choose any of the four configured persona names.
Example manifest structure (paths are examples, not supplied audio):

```json
[
  {"language":"hi","speaker":"Kaito","wav":"hindi.wav","reference":"आज मौसम अच्छा है"},
  {"language":"hinglish","speaker":"Yuki","wav":"hinglish.wav","reference":"आज Python पढ़ना है"}
]
```

```sh
python eval/local_inference_smoke.py --multilingual-manifest /path/to/cases.json
```

The runner preserves Devanagari combining marks in WER, requires both
languages, validates reference WAV format, checks reply script coverage, and
measures synthesized speech round-trip recognition error. It fails on missing
recordings or failed quality thresholds (input WER > 0.50 or output WER > 0.65).
Round-trip ASR is a proxy, not a human pronunciation or code-switching quality
assessment. No multilingual audio or model weights are bundled, and the
multilingual validation has not yet been run.

## Memory and fictional relationships

Local AI rooms retain up to 16 entries per friend in memory, including addressed
human turns and that friend's playback-supported statements. The last seven
shared entries and up to three older scoped entries inform each response.
Current group conversation remains shared; this is persona-specific recall,
not a private call or persistent memory. Fictional relationships are explicitly
labelled in the prompt. Clear room memory cancels active work, revokes the
grant, clears all recall and shared history, and removes displayed captions.
Leaving or disconnecting also clears memory. No database or external store.

## Measure latency with actual local models

Configure all weights and start the API with `NAKAYOSHI_PREWARM=1`.
With the browser disconnected, run:

```sh
python eval/latency_benchmark.py --trials 20 --report artifacts/predictive.json
```

Restart the API with `NAKAYOSHI_PREWARM=1` and
`NAKAYOSHI_DISABLE_PREDICTION=1`, then run the same command with
`--report artifacts/baseline.json`. This disables early recognition and
predictive dialogue for an otherwise identical final-endpoint baseline.
Each trial sends original recorded speech through the actual local HTTP and
WebSocket transport at 20 ms cadence, records the time from the final voiced
reference frame to first received PCM, and stops without a playback receipt.
Failures are counted and cause a nonzero exit; p50/p95/p99 use nearest rank
on successful samples only. Use at least 100 trials for a useful p99 estimate.
The report includes the prediction setting and client environment. The existing
Chromium smoke separately records fixture click-to-speaking UI observation.
Neither measure is microphone-to-speaker acoustic latency or real-world
network performance. No model timings have yet been measured.

## Provider resilience and private calls

The local inference adapter has separate recognition and dialogue circuit
breakers. Each operation can retry once before speech is exposed; after a
clause has been yielded, a failure stops the reply instead of replaying it.
Three consecutive failures open that stage for 15 seconds. Each recognition
or next-clause wait has a 20-second deadline. Native inference may continue
until its current call exits; its existing serialized slot is not released
early. No paid, remote, or prerecorded fallback is selected automatically.
A failed reply is visible in the client, and the user can retry a turn.

Before joining a diagnostic room, select one to four friends. The server
validates the roster, binds it to the room incarnation, restricts routing,
rounds, prediction, memory and social handoffs to participants, and rejects
explicit invitations to absent friends. One-friend calls cannot enter
spectator/group mode. The existing LiveKit fixture transport still requires
the full roster. Each room has fresh ephemeral memory; no private history
carries to another room. Local AI rooms also expose topic starter buttons,
which populate the message composer without starting a turn automatically.

## Group conversation and spectator mode

With the Local AI conversation profile, choose **Group conversation** or
**Spectator** above the message composer, enter a topic, then send it.
The optional selected friend speaks first; otherwise a transparent topic
affinity heuristic chooses one. Up to four grants are allowed per topic.
After each playback-supported reply, the room selects one different friend
using direct address, topic affinity and participation counts. The next
friend receives only the committed ledger and a group-conversation prompt.
Spectator mode asks friends to address each other while the user listens.

The microphone stays open. Speaking, Stop, a new typed turn or Leave cancels
the remaining conversation; an unconfirmed interruption pauses handoff.
Uncertain playback stops the chain rather than treating generated text as
heard. The diagnostic fixture profile rejects these modes; ordinary direct
and explicit four-friend rounds are unchanged. This is bounded heuristic
routing, not yet learned speaker scoring or validated spontaneous dialogue.

## Try the hard cases

1. Join and click **Play Kaito’s test**. Speak for a moment or press **Stop reply**.
   Microphone capture stays live. The old reply must remain silent.
2. With **Auto route** selected, type `Wait, Shin, it was the introduction.`
   Shin receives a new grant and plays his test voice. A friend selected in the
   dropdown takes precedence over a spoken/typed name.
3. Play **All four · Yuki first**. Only one voice plays at a time; a 750 ms listen
   window separates drained replies. Stop or a confirmed interruption clears
   every remaining invitation.
4. Interrupt Kaito before the second aligned test clause finishes. A canceled
   reply's generated caption is replaced by complete supported clauses only.
   The regression suite checks that the unheard `Neha tomorrow` fact is absent
   from the next friend's context.
5. Leave and rejoin. The old mic track and audio context are released. The new
   room has a fresh incarnation and starts with empty context.

The experimental energy detector ducks after two 20 ms positive windows and
confirms sustained input at 180 ms. These are **algorithm settings**, not measured
acoustic guarantees. Coughs, long acknowledgments, fan noise, and speaker echo
can cause false stops. Turn it off to test manual Stop and routing separately.
Silence alone never starts an unsolicited AI conversation.

## Use local LiveKit/WebRTC

Install the official [LiveKit Server 1.13.11](https://github.com/livekit/livekit/releases/tag/v1.13.11)
for your operating system and make `livekit-server` available on PATH. Then:

```sh
python -m pip install -e ".[dev,rtc]"
npm ci
python scripts/dev.py --livekit
```

Open http://127.0.0.1:3000 and select **WebRTC · local LiveKit** before Join.
The launcher starts the server, API and web client with the included local
development settings. On Windows, an executable path can be passed after
`--livekit` if it is not on PATH. Ctrl+C stops the launched process groups.

The local configuration uses signaling TCP 7880, RTC TCP 7881 and UDP 7882.
It supports the same computer, one human and the worker representing four AI
seats. It is not a phone-over-LAN, public hosting, HTTPS/TURN or production-auth
configuration. Its included API key/secret are public development examples.
This version rejects non-loopback media URLs and never switches to a paid service.

In WebRTC mode audio uses Opus/WebRTC; the authenticated WebSocket carries
control only. The original permitted mic track is published once. Each reply
gets a new track SID and a new immutable AudioWorklet output gate. No HTML
audio sink or reused per-track gate can play around the controller. The SDK
shares the app's existing AudioContext.

WebRTC receiver playback is currently **uncalibrated**. Its silence-based end
heuristic can cut a very late tail. It reports `uncertain`, and the server
commits no assistant text even if a client claims precise progress. Actual
speaker continuity is retained. The diagnostic mode retains sample-aligned
clause history. Calibrated WebRTC history remains required before live AI beta.

The real server could not start in this execution environment because OS
network-interface discovery is restricted. The native audio-source lifecycle,
SDK-mocked publication races and actual worklet code pass. A live WebRTC call,
browser behavior and acoustic cutoff remain unverified here. See
[docs/validation.md](docs/validation.md) for the exact verification boundary.

## What is implemented

| Part | Current behavior |
| --- | --- |
| Room | One human, four stable persona/voice IDs, one audible AI grant |
| Turn controller | Serial, I/O-free reducer; monotonic generation and turn revision |
| Cancellation | Local audio-thread hard gate, server task cancellation, final writer fence |
| Media binding | Unique grant + binding on every diagnostic PCM packet; never reused |
| WebRTC adapter | One native publication/SID per reply; queue clear, unpublish, late-result cleanup |
| Browser WebRTC | Immutable per-SID gate; one capture/context; no duplicate PCM control traffic |
| Late work | Old bind, ready, media, completion, receipt, Stop, and clear cannot revive an old reply |
| Human input | One continuous mic capture; 250 ms pre-roll; bounded utterance buffer |
| Routing | Tap, conservative vocatives/lists, invited rounds, continuity, deterministic tie break |
| Context | Complete aligned clauses supported by conservative playback receipts; no character interpolation |
| Playback | Completion and drain are separate; captions remain provisional until reconciliation |
| Failure | Candidate/ready/drain timeouts, bounded queues, fresh room on reconnect |
| Privacy | Ephemeral input/context; no raw audio or conversation in diagnostics or disk writes |
| Provider choice | Prerecorded fixtures by default; optional local inference with your own model weights; no automatic hosted fallback |

## Continuous integration

[GitHub Actions](https://github.com/ashoka0402/Naka-yoshi/actions/workflows/ci.yml)
runs on pushes to main, pull requests targeting main, and manual dispatches.
The three jobs run the Python/RTC SDK tests and actual HTTP/WebSocket smoke,
the TypeScript/worklet tests and production build with a real Chromium
browser, and a checksum-pinned local LiveKit SFU/Opus integration.
A blocked integration or failed assertion fails its job; no checked-in
historical validation report is accepted as proof of a new run. Generated
reports and logs are attached to each run where available.

Unit tests use controlled inputs and some explicit test doubles to exercise
actual application code; these are not real inference tests. Browser and RTC
smokes use synthetic input and do not measure acoustic behavior. The optional
local AI profile requires separately installed weights and is not exercised
by this hosted CI. Do not interpret a green workflow as validation of real
STT/LLM/TTS, Hindi–English quality, acoustic latency, or device behavior.

## Checks

```sh
python -m ruff check services scripts eval
python -m pytest -q
npm run typecheck
npm test
npm run build
```

Exercise the real ASGI server and tagged audio stream without a browser:

```sh
python eval/wire_smoke.py --start-api
```

This starts a temporary API on port 8000, verifies cancellation, a complete
handoff/PCM stream, drain reconciliation, and fresh-room cleanup, then stops it.
Use an unused port 8000 for this command. Its playback receipts are synthetic.

For the real LiveKit integration check, run `python scripts/dev.py --livekit`,
then in another terminal:

```sh
python eval/livekit_smoke.py
```

This runner publishes a synthetic microphone, decodes non-silent Opus replies,
checks a new SID on handoff, cancellation, continued input and uncertain history.
It writes `artifacts/livekit-smoke.json`. It can start isolated test services
with its `--server` executable-path and `--start-api` options. It returns exit
code 2 and a blocked result when this environment denies server startup.
It is not a browser or acoustic measurement.

The Python suite covers reducer races, all 12 directed cross-friend handoffs,
same-friend continuity, interrupted history, microphone prefix retention,
bounded output, ticket/origin checks, and cleanup. Vitest executes the actual
AudioWorklet source in a simulated audio environment, including soft duck,
hard stop, continued capture, and late-media rejection.
Install the `rtc` extra to include the SDK lifecycle and token tests; without
that extra those optional modules are skipped.

For the real Chromium smoke test, install its optional dependency:

```sh
python -m pip install -e ".[browser]"
python -m playwright install chromium
```

Start the API and web app, then:

```sh
python eval/browser_smoke.py
```

With the configured local LiveKit server running, use
`python eval/browser_smoke.py --transport livekit` for the same browser checks
through the WebRTC path. This check remains unverified in this environment.

If Chromium is already installed, set `CHROMIUM_PATH` to its executable. This
test uses a synthetic microphone and verifies actual browser/worklet behavior;
it is not an acoustic loopback, accent, speech recognition, or Bluetooth test.

## Structure

```text
apps/web/                 Five-seat UI, independent media fence, AudioWorklet
services/api/             Local room creation, single-use tickets, WebSocket boundary
services/room/            Pure floor reducer, async effects runner, input ring
services/room/adapters/   Offline fixture adapter, future speech interfaces, policy
services/room/media/      LiveKit publications, microphone subscription and scoped token settings
packages/protocol/        Canonical generated JSON Schema
eval/                     Reducer/race/API/worklet tests and original speech fixtures
scripts/                  Local launcher, protocol export, offline fixture generation
docs/                     Implementation decisions and next milestone
```

`services/room/protocol.py` is the client-event source of truth. After editing it,
run `npm run protocol` to regenerate the JSON Schema and TypeScript definitions.

## Next milestone

Run the real WebRTC check and desktop browser/loopback acceptance on an unrestricted
machine, then calibrate receiver-side playback evidence. Validate the experimental local recognition, dialogue, and TTS pipeline with
real model weights across all four personas. Keep the same race suite and add real acoustic measurements before
tuning toward the 500 ms median goal. Hosted adapters remain a separate explicit
configuration decision; none is contacted by this build.

See [docs/implementation.md](docs/implementation.md) for the boundaries that the
next milestone must preserve.
