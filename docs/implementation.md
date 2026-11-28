# Implementation v0.2.0 · 20 November 2026

## The hardest task first

The first slice is the interruption and floor-control foundation from V0/V3,
exercised through a five-seat browser room. It is not a declaration that the
architecture plan's V1–V4 media/inference/device release gates are complete.

The key invariant is independent of the selected voice engine: a retired reply
can never regain audibility or write speculative text into the shared ledger.

## Diagnostic transport and ownership

The browser and loopback API exchange versioned control messages and tagged
PCM16, mono, 24 kHz packets through one WebSocket. A binary packet contains a
little-endian uint32 header length, a UTF-8 JSON header, then little-endian PCM16.
The header carries `v`, `grant`, `binding`, `offset`, and `rate`. Each binding
belongs to one grant forever. Noncontiguous offsets fail closed.

The WebSocket PCM mode remains available for deterministic diagnosis. In the
new WebRTC mode it carries control only; incoming binary microphone packets
are rejected. The media path is a local, explicitly selected LiveKit room with
one human identity and one service identity.

## LiveKit media adapter

The API issues a five-minute token scoped to one room/human identity, microphone
publication and subscription. It grants no room-admin or data-publish permission.
The worker's separate service token stays on the server. Only the expected human
microphone is subscribed; only that worker's audio is considered by the browser.
The current media configuration allows only loopback URLs.

Each grant publishes a new native source and unique immutable track SID with
60 ms worker-side headroom. Readiness requires the browser's matching per-SID
source/gate to exist. Publication is shielded from caller task cancellation;
a native result arriving after cancellation is cleared and unpublished. At
most four active/retiring resources are admitted. Failure to retire closes the
room. No output source or gate is reused for a subsequent reply.

The browser uses a separate immutable AudioWorklet node for each publication.
Reusing one shared worklet input for different decoded tracks would allow an
old render quantum to enter a newer grant's gate; that design is avoided.
The publication nodes and microphone controller share the same audio-thread
scope and AudioContext. A confirmed mic takeover invalidates their grant
locally before network/control delivery. The final output graph has no
unmanaged HTML audio attachment. The LiveKit SDK receives the existing context
so it does not allocate a second one.

Stop retires the reply while retaining the microphone and RTC connection.
Leave stops both. A reconnect, worker departure or mic stream replacement fails
closed; a fresh incarnation is required. A late subscription after Leave cannot
allocate another graph. Failed joins reclaim the API room even if cleanup raises.

WebRTC production-complete differs from client drain. After completion, the
gate uses at least 350 ms of decoded silence as an end heuristic and irreversibly
closes. A sufficiently delayed tail can be truncated. This is not sample
alignment and never supplies text evidence. The server forces all RTC receipts
to `uncertain` with zero supported samples, including a client claiming otherwise.
`output.started` preserves speaker continuity without assistant text commitment.
Calibrated receiver evidence remains unfinished.

The room reducer owns the active grant, revision, invited queue, and ledger.
Its methods contain no awaits. Producers recheck the grant after loading,
readiness waits, and queue insertion. The final writer checks again. The
browser's `OutputFence` and AudioWorklet independently enforce monotonic grants.
No HTML audio element can bypass the managed gain/output path.

The audio worklet does capture, experimental energy detection, gain ramping,
and sample playback. It never copies input into output. Hard takeover closes
the old output on the audio thread before notifying the server. If a new grant
crosses a human onset in flight, the worklet refuses to open it and requests a
targeted stop. A later noise-clear cannot reopen a retired grant.

## Three independent forms of completion

1. Producer completion means no more samples will be generated.
2. Browser drain means the tagged samples passed through the managed renderer
   and a conservative device-latency tail elapsed.
3. Context commitment means complete aligned clauses are supported by receipts.

The controller keeps the grant until both producer completion and drain, or
until explicit revocation. A missing drain receipt times out after five seconds.
An interruption candidate without a verdict times out after 400 ms and fails
closed. A missing ready handshake times out after five seconds.

## Playback evidence and its limits

The fixture producer declares exact sample boundaries for each original test
clause. The browser reports a lower-bound PCM cursor, subtracting available
browser base/output latency plus an 80 ms margin. It waits an additional tail
before final drain. This is a renderer estimate, not proof of acoustic output,
OS volume, listener attention, or Bluetooth buffering.

The ledger records that evidence as `render_estimate`. During a gain dip,
history is capped at the candidate's conservative position; even a later
false-clear cannot commit obscured later clauses. This deliberately loses some
otherwise heard content. A receipt marked `uncertain` commits nothing. A
receipt beyond the transmitted sample offset is rejected rather than clamped.
Partial clauses are omitted in full. There is no character-percentage guess.

The browser ends the room if audio is suspended or the page becomes hidden,
so it never resumes old queued output after a suspended tab. The
WebRTC adapter reports `uncertain` until it has its own calibrated evidence.

## Group behavior

All four voice fixtures are original synthetic speech generated offline with
FFmpeg's Flite filter. Four personas are inexpensive roster records; only the
selected grant starts a producer. No background model or recognizer session is
started for the silent seats. The shared context contains labelled human turns
and supported assistant clauses, bounded to ten recent entries for adapters.

Routing currently uses small deterministic rules, not general language
understanding. A selected friend wins, then simple vocatives and explicit
lists/rounds, then last-speaker continuity. Quoted/reported names are filtered
conservatively. Unhandled phrasing can be resolved by a tap. The implementation
does not claim production name or Hinglish accuracy.

Only requested rounds automatically advance, with a 750 ms listen window after
actual drain. Human candidates pause the queue; confirmed takeover or global
Stop clears it. Unsolicited friend reactions, patient mode, persistent memories,
model speculation, and native speech engines are not implemented.

## Resource and data boundaries

The default launcher binds to loopback and accepts localhost browser origins.
Room IDs and single-use join tickets are unpredictable. Tickets travel in the
first WebSocket message, never a URL. The server rechecks consumption after
authentication to fence simultaneous sockets. Unused rooms expire after 120
seconds; failed joins can abandon an unused ticket. At most one local room is
admitted. This is development access control, not production user authentication.

Microphone pre-roll retains 250 ms. Once onset is observed, an in-memory current
utterance buffer is capped at 20 seconds. Reply cancellation does not reset it.
Mute and Leave clear raw buffers; Leave cancels and awaits tracked producers,
stops browser tracks, closes the AudioContext, and removes ephemeral context.
No recognizer currently consumes this buffer. An overflow is flagged for the
future recognition adapter rather than silently presented as a complete turn.

The output queue has a 12-item limit, the browser PCM queue a two-second limit,
and a delayed socket write a 500 ms deadline. Slow consumers close the room.
The application does not drop arbitrary midword PCM to catch up. Production
headroom and mobile jitter behavior still require tuning.

No hosted SDK or model downloader runs. Policy rejects external text, external
audio, and billable inference by default; future adapters must authorize before
I/O. The fixture inference test runs with socket connections denied. Broader
production egress enforcement still belongs in deployment configuration.

## Required next work

1. Run the LiveKit adapter through its real integration runner and browser
   acceptance on an unrestricted machine. This environment denies network-interface
   discovery before the SFU can start. Native queue lifecycle, publication race
   simulations and actual audio-thread code are tested here; real Opus exchange
   and browser behavior are not claimed. Gather headset/loudspeaker loopback
   measurements and calibrate receiver history.
2. Implement one local STT → dialogue → TTS pipeline with resident, explicitly
   downloaded weights. Add endpointing without restarting the capture stream.
3. Replace the experimental energy heuristic with a validated detector and
   labelled backchannel/takeover evaluation. Test English, Indian English, and
   Hindi–English code switching before making support claims.
4. Benchmark last human phoneme → first meaningful AI phoneme on the target
   hardware. Include endpointing, cold starts, wrong speculation, and all twelve
   handoffs. Current code does not establish the 500 ms target.
5. Add production authentication, consent/preferences, HTTPS/TURN, quota,
   deployment, soak tests, and memory controls before a private beta.
