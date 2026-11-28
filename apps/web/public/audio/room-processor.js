/* One audio sink. Mic is observed/sent but is NEVER copied into output.
 * Gate, gain ramp, PCM cursor, and experimental onset detection run on the
 * audio thread. A server cancel/React rerender is not required to silence it.
 */
const ROOM_CONTROLLERS = new Map();
class RoomProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.incarnation = "";
    this.highest = 0;
    this.reply = null;
    this.enabled = false;
    this.rtc = false;
    this.vadEnabled = true;
    this.safety = Math.ceil(sampleRate * 0.12);
    this.gain = 1;
    this.target = 1;
    this.noise = 0.002;
    this.threshold = 0.018;
    this.mic = new Int16Array(480);
    this.micUsed = 0;
    this.inputSample = 0;
    this.windowEnergy = 0;
    this.windowSamples = 0;
    this.positive = 0;
    this.negative = 0;
    this.candidate = null;
    this.candidateCount = 0;
    this.meterFrames = 0;
    this.port.onmessage = ({ data }) => this.command(data);
  }

  generation(grant) {
    const prefix = this.incarnation + ":";
    if (typeof grant !== "string" || !grant.startsWith(prefix)) return -1;
    const suffix = grant.slice(prefix.length);
    if (!/^[1-9]\d*$/.test(suffix)) return -1;
    const value = Number(suffix);
    return Number.isSafeInteger(value) ? value : -1;
  }

  revoke(grant) {
    this.highest = Math.max(this.highest, this.generation(grant));
    if (this.reply && this.reply.grant === grant) {
      this.reply.queue.length = 0;
      this.reply = null;
      this.port.postMessage({ type: "playback.stopped", grant });
    }
  }

  command(data) {
    if (data.type === "init") {
      // A worklet is created per join. An incarnation cannot be swapped in place.
      if (this.incarnation) return;
      this.incarnation = data.incarnation;
      this.rtc = data.transport === "livekit";
      ROOM_CONTROLLERS.set(this.incarnation, this);
      this.safety = Math.max(Math.ceil(sampleRate * 0.08), data.safetySamples);
    } else if (data.type === "capture") {
      this.enabled = data.enabled;
      if (!this.enabled) {
        this.mic.fill(0); this.micUsed = 0;
        if (this.candidate && !this.candidate.confirmed) {
          this.port.postMessage({ type: "interrupt.clear", ...this.candidate });
        }
        this.candidate = null;
        this.positive = this.negative = 0;
        this.target = 1;
      }
    } else if (data.type === "vad") {
      this.vadEnabled = data.enabled;
      if (!data.enabled) {
        if (this.candidate && !this.candidate.confirmed) {
          this.port.postMessage({ type: "interrupt.clear", ...this.candidate });
        }
        this.candidate = null;
        this.positive = this.negative = 0;
        this.target = 1;
      }
    } else if (data.type === "arm") {
      const generation = this.generation(data.grant);
      if (generation <= this.highest) return;
      this.highest = generation;
      if (this.candidate) {
        // Human onset may cross a new grant on the wire. Never let it open a sink.
        this.reply = null;
        this.port.postMessage({ type: "playback.blocked", grant: data.grant });
        return;
      }
      this.reply = {
        grant: data.grant, binding: null, queue: [], queued: 0, expected: 0,
        cursor: 0, frameOffset: 0, started: false, audible: false,
        complete: null, tail: 0, reportAt: 2400,
      };
      this.gain = this.target = this.candidate ? 0.08 : 1;
    } else if (data.type === "bind") {
      if (!this.reply || this.reply.grant !== data.grant || this.reply.binding) return;
      this.reply.binding = data.binding;
      if (!this.rtc) this.port.postMessage({ type: "output.ready", grant: data.grant, binding: data.binding });
    } else if (data.type === "revoke") {
      this.revoke(data.grant);
    } else if (data.type === "stop") {
      if (this.reply) this.revoke(this.reply.grant);
    } else if (data.type === "pcm") {
      if (this.rtc) return;
      const r = this.reply;
      if (!r || r.grant !== data.grant || r.binding !== data.binding) return;
      const pcm = new Int16Array(data.pcm);
      if (data.offset !== r.expected || pcm.length > 480 || !pcm.length
          || r.queued + pcm.length > sampleRate * 2) {
        this.revoke(data.grant);
        this.port.postMessage({ type: "playback.fault", code: "media_discontinuity" });
        return;
      }
      r.queue.push(pcm); r.queued += pcm.length; r.expected += pcm.length;
    } else if (data.type === "complete") {
      if (this.reply && this.reply.grant === data.grant) this.reply.complete = data.total;
    } else if (data.type === "expire_candidate") {
      if (this.candidate && this.candidate.candidate === data.candidate) {
        if (this.reply) this.revoke(this.reply.grant);
        this.candidate.confirmed = true;
      }
    }
  }

  heard() { return this.reply ? Math.max(0, this.reply.cursor - this.safety) : 0; }

  observe(rms) {
    if (!this.vadEnabled) return;
    const speech = rms > Math.max(this.threshold, this.noise * 4);
    if (!speech && !this.reply && !this.candidate) {
      this.noise = this.noise * 0.98 + rms * 0.02;
    }
    if (speech) {
      this.positive += 20; this.negative = 0;
      if (!this.candidate && this.positive >= 40) {
        this.candidate = {
          candidate: `c${++this.candidateCount}`, grant: this.reply?.grant || null,
          input_sample: Math.max(0, this.inputSample - Math.round(sampleRate * 0.04)),
          played_samples: this.heard(), confirmed: false,
        };
        this.target = 0.08; // approximately -22 dB, ramped below in 10 ms
        this.port.postMessage({ type: "interrupt.candidate", ...this.candidate });
      }
      if (this.candidate && !this.candidate.confirmed && this.positive >= 180) {
        this.candidate.confirmed = true;
        const grant = this.candidate.grant;
        if (grant) this.revoke(grant); // closes on the audio thread before any network action
        this.port.postMessage({ type: "interrupt.confirm", ...this.candidate });
      }
    } else {
      this.negative += 20;
      if (this.negative >= 80) {
        if (this.candidate && !this.candidate.confirmed) {
          this.port.postMessage({ type: "interrupt.clear", ...this.candidate });
          // A tombstoned grant has no reply to restore.
          if (this.reply?.grant === this.candidate.grant) this.target = 1;
        }
        this.candidate = null; this.positive = 0;
      }
    }
  }

  process(inputs, outputs) {
    const output = outputs[0]?.[0];
    if (!output) return true;
    output.fill(0);
    const mic = inputs[0]?.[0];
    if (this.enabled && mic) {
      for (let i = 0; i < mic.length; i++) {
        const value = Math.max(-1, Math.min(1, mic[i]));
        if (!this.rtc) this.mic[this.micUsed++] = Math.round(value * (value < 0 ? 32768 : 32767));
        this.windowEnergy += value * value; this.windowSamples++; this.inputSample++;
        if (this.micUsed === 480) {
          const pcm = this.mic.buffer;
          if (!this.rtc) this.port.postMessage({ type: "mic.frame", pcm }, [pcm]);
          this.mic = new Int16Array(480); this.micUsed = 0;
        }
        if (this.windowSamples >= sampleRate * 0.02) {
          const rms = Math.sqrt(this.windowEnergy / this.windowSamples);
          this.observe(rms);
          if (++this.meterFrames % 5 === 0) {
            this.port.postMessage({ type: "mic.level", level: Math.min(1, rms * 8) });
          }
          this.windowEnergy = this.windowSamples = 0;
        }
      }
    }
    if (this.rtc) return true; // Private immutable publication gates render WebRTC audio.
    const r = this.reply;
    if (!r?.binding) return true;
    if (!r.started && (r.queued >= 1440 || r.complete !== null)) r.started = true;
    if (!r.started) return true;
    for (let i = 0; i < output.length; i++) {
      const frame = r.queue[0];
      if (frame) {
        const raw = frame[r.frameOffset++] / 32768;
        const step = 1 / (sampleRate * 0.01);
        this.gain += Math.max(-step, Math.min(step, this.target - this.gain));
        output[i] = raw * this.gain;
        r.cursor++; r.queued--;
        if (!r.audible && Math.abs(output[i]) > 0.001) {
          r.audible = true;
          this.port.postMessage({ type: "playback.started", grant: r.grant });
        }
        if (r.frameOffset === frame.length) { r.queue.shift(); r.frameOffset = 0; }
      } else if (r.complete !== null && r.cursor === r.complete) {
        r.tail++;
      }
    }
    if (r.cursor >= r.reportAt) {
      r.reportAt = r.cursor + 2400;
      this.port.postMessage({ type: "output.progress", grant: r.grant, binding: r.binding,
        played_samples: this.heard(), confidence: "render_estimate" });
    }
    if (r.complete !== null && r.cursor === r.complete && r.tail > this.safety + 480) {
      this.port.postMessage({ type: "output.drained", grant: r.grant, binding: r.binding,
        played_samples: r.cursor, confidence: "render_estimate" });
      // Wait for the server to revoke; keep sending no extra drain events.
      r.complete = null;
    }
    return true;
  }
}
registerProcessor("room-duplex", RoomProcessor);

/* Every SID has a separate node with an immutable identity. A delayed old
 * MediaStreamSource can never flow into a new grant's decoder/gate input.
 * All processors in this AudioContext share the controller above on the audio
 * thread, so mic onset can close every old gate without a main-thread roundtrip.
 */
class RtcPublicationProcessor extends AudioWorkletProcessor {
  constructor() {
    super(); this.binding = null; this.closed = false; this.ready = false;
    this.gain = 1; this.quiet = 0; this.afterComplete = 0;
    this.port.onmessage = ({ data }) => {
      if (data.type === "init" && !this.binding) {
        this.incarnation = data.incarnation; this.grant = data.grant; this.binding = data.binding;
      } else if (data.type === "close") {
        this.closed = true;
        this.port.postMessage({ type: "playback.stopped", grant: this.grant });
      }
    };
  }

  process(inputs, outputs) {
    const output = outputs[0]?.[0];
    if (!output) return true;
    output.fill(0);
    if (this.closed || !this.binding) return true;
    const owner = ROOM_CONTROLLERS.get(this.incarnation);
    const r = owner?.reply;
    if (!r || r.grant !== this.grant || r.binding !== this.binding) return true;
    if (!this.ready) {
      this.ready = true;
      this.port.postMessage({ type: "output.ready", grant: this.grant, binding: this.binding });
    }
    const input = inputs[0]?.[0];
    for (let i = 0; i < output.length; i++) {
      const raw = input?.[i] || 0;
      const step = 1 / (sampleRate * 0.01);
      this.gain += Math.max(-step, Math.min(step, owner.target - this.gain));
      output[i] = raw * this.gain;
      if (!r.audible && Math.abs(output[i]) > 0.001) {
        r.audible = true;
        this.port.postMessage({ type: "playback.started", grant: this.grant });
      }
      this.quiet = Math.abs(raw) < 0.001 ? this.quiet + 1 : 0;
      if (r.complete !== null) this.afterComplete++;
    }
    // Uncalibrated receiver silence is an end-of-playback heuristic only.
    // It supplies no sample/text evidence and can truncate a very late tail.
    if (r.complete !== null && r.audible && this.quiet >= sampleRate * 0.35
        && this.afterComplete >= sampleRate * 0.35) {
      this.closed = true;
      this.port.postMessage({ type: "output.drained", grant: this.grant, binding: this.binding,
        played_samples: 0, confidence: "uncertain" });
      this.port.postMessage({ type: "playback.stopped", grant: this.grant });
    }
    return true;
  }
}
registerProcessor("rtc-publication", RtcPublicationProcessor);
