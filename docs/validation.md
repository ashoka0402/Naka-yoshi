# Validation v0.2.0 · 20 November 2026

| Check | Result |
| --- | --- |
| Python reducer, runtime, input, policy, API, token and LiveKit lifecycle suite | 70 passed |
| TypeScript fences, attachment races and actual AudioWorklet source | 18 passed |
| Delayed old-event replay | All 5,040 permutations passed, within one Python test |
| Directed cross-friend handoffs / same-friend continuity | All 12 / all four covered |
| Running diagnostic ASGI HTTP/WebSocket stream | Five checks passed; 10,520 ms total fixture run |
| Real native LiveKit audio-source capture, clear, drain and close | Passed |
| Python lint, TypeScript checking and Next.js production build | Passed |
| Real self-hosted LiveKit/Opus call | Blocked before startup; zero live RTC checks executed |
| Complete browser/UI smoke | Previously blocked before execution by environment restrictions |
| Acoustic loopback, accent/backchannel quality, Bluetooth, mobile or TURN | Not measured |
| Live STT/LLM/TTS and 500 ms conversational reply | Not implemented/measured in this slice |

The real LiveKit 1.13.11 Linux binary was fetched from its official release and
its archive SHA-256 matched the published checksums:
`1e9ee90ca301e1842b2887fc77cb122759756a9c8aeb4334ee91de3325ec43fb`.
It could not start because network-interface discovery returned
`netlinkrib: operation not permitted`. The integration runner records
`environment_denied_network_interface_discovery` and returns exit code 2.
No permissions or network-isolation controls were bypassed.

Python LiveKit 1.3.0, livekit-api 1.2.3 and browser SDK 2.24.1 were used. Native
PCM queue APIs were exercised directly. Publication/cancellation races use a
controllable SDK facade, so they do not certify a real SFU, decoder or network.
The worklet tests execute the actual JavaScript processors, including an old
decoder remaining connected while a new grant starts and an audio-thread
takeover without main-thread message delivery.

WebRTC receipts deliberately cannot commit assistant facts in this version.
The server enforces that limit, including a client claiming precise progress.
The receiver end heuristic can truncate a very late tail. Diagnostic PCM still
uses aligned clauses and conservative render estimates. Neither mode certifies
acoustic output, OS volume, device buffering or listener attention.

The ordinary wire smoke was rerun after the media refactor and passed. It uses
synthetic receipts and validates the diagnostic path only. The real RTC runner,
browser runner and commands for another machine are in the README.

## 29 November 2026 CI baseline (commit a659516)

The first hosted CI run completed. The real Chromium/production build job and
real local LiveKit/Opus integration job passed. Backend lint failed on three
line-length violations, so pytest and HTTP/WebSocket smoke did not execute in
that job. See [run 46294786572](https://github.com/ashoka0402/Naka-yoshi/actions/runs/46294786572).
The following changes fix the reported lint errors and add an opt-in actual
model-inference runner; its results are not yet measured. Receiver acoustic
calibration and Hindi/Hinglish verification remain open.

## Streaming inference follow-up

CI run [46302721579](https://github.com/ashoka0402/Naka-yoshi/actions/runs/46302721579)
passed Chromium and LiveKit again but stopped backend execution at an import
formatting violation in the new inference runner. This change fixes that issue
and implements sentence-level streamed LLM/TTS and first-clause timings.
Sentence-boundary tests exercise the actual splitter; model streaming and
cancellation require installed models and are not yet validated by this run.

## Adaptive endpoint and early recognition

[CI run 46303340325](https://github.com/ashoka0402/Naka-yoshi/actions/runs/46303340325)
passed all three hosted jobs before this change. The new adaptive energy
endpoint and one speculative recognition snapshot are covered by PCM decision
and runtime tests. No model timing, VAD accuracy, or end-to-end latency claim
is made. Early recognition is invalidated on resumed speech, and only a final
endpoint can commit a transcript. Speculative dialogue and TTS are not enabled.

## Predictive local speech and multilingual evaluation

[CI run 46303687015](https://github.com/ashoka0402/Naka-yoshi/actions/runs/46303687015)
passed all three jobs before this change. Prediction is limited to one stream
with a bounded queue, private until final recognized context and speaker match.
Tests use real control/queue/metric logic with clearly identified fixture audio.
The multilingual runner needs actual consented Hindi/Hinglish reference WAVs
and local models; no results, language-quality claims or latency gains are
reported until those inputs are supplied and execution succeeds.

## Scoped memory and latency benchmarking

New code adds bounded session-local persona recall, explicit fictional
relationships and clear-memory revocation. The loopback model benchmark
measures actual first received PCM from the last voiced reference frame;
its baseline disables prediction and early recognition. The browser smoke
also records fixture click-to-speaking UI observation. No actual model
benchmark, acoustic result, or multilingual quality result has been obtained
in this environment. Failed benchmark trials are retained and fail the run.

## Local recovery and configurable rooms

The resilience tests inject controlled failures into the real retry and circuit
logic. Roster tests use the actual reducer and FastAPI request/WS boundary.
These do not certify native model recovery, long-call load, or acoustic quality.
No external provider or paid fallback is configured. Private rooms are
session-local, not cross-call persistent or multi-user authenticated sessions.

## Deployment preparation

[CI run 46311480464](https://github.com/ashoka0402/Naka-yoshi/actions/runs/46311480464)
passed all three jobs before this change. Deployment adds a fourth CI job that
builds real diagnostic containers, verifies Basic Auth and HTTPS, and connects
over an authenticated WSS room. A publicly trusted certificate, actual local
model image and live external deployment are not yet verified. This is a
single-owner configuration, not public multi-user production certification.
