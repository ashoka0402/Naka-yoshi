import { OutputFence } from "./fence";
import type { RoomClientEvent } from "./protocol.generated";
import { LiveKitConnection, PublicationGraph, type MediaJoin } from "./livekit";

export type FriendId = "mira" | "kabir" | "anya" | "rohan";
export type Persona = { id: FriendId; name: string; description: string; voice: string };
export type Snapshot = {
  room: string; incarnation: string; revision: number; roster: Persona[];
  active: { grant: string; speaker: FriendId; binding: string | null; ready: boolean } | null;
  social_mode?: "social" | "spectator" | null; social_remaining?: number;
  memory_counts?: Record<FriendId, number>;
  pending: FriendId[]; muted: boolean; ended: boolean; profile: "local_fixture" | "local_pipeline";
};
export type Trace = { ms: number; code: string };
export type Bubble = {
  grant: string; speaker: FriendId; text: string; status: "preview" | "heard" | "cut" | "uncertain";
};
type PayloadFor<K> = RoomClientEvent extends infer E
  ? E extends { type: infer T; payload: infer P } ? K extends T ? P : never : never : never;
type Command = {
  [K in RoomClientEvent["type"]]: {
    type: K; payload: PayloadFor<K>; grant?: string | null;
  }
}[RoomClientEvent["type"]];
type Callbacks = {
  snapshot: (snapshot: Snapshot) => void;
  level: (level: number) => void;
  playback: (speaker: FriendId | null) => void;
  bubble: (bubble: Bubble) => void;
  trace: (trace: Trace) => void;
  ended: (reason?: string) => void;
  memoryCleared?: () => void;
  notice?: (message: string) => void;
};

function apiBase() {
  const configured = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";
  return configured === "/" ? window.location.origin : configured.replace(/\/$/, "");
}

export class RoomSession {
  private context: AudioContext | null = null;
  private stream: MediaStream | null = null;
  private source: MediaStreamAudioSourceNode | null = null;
  private output: GainNode | null = null;
  private rtc: LiveKitConnection | null = null;
  private graph: PublicationGraph | null = null;
  private node: AudioWorkletNode | null = null;
  private socket: WebSocket | null = null;
  private fence: OutputFence | null = null;
  private room = "";
  private incarnation = "";
  private joinTicket = "";
  private seq = 0;
  private serverSeq = 0;
  private closed = false;
  private started = performance.now();
  private speakers = new Map<string, FriendId>();
  private audibleGrant: string | null = null;
  private captions = new Map<string, string>();
  private visibility = () => { if (document.hidden) this.leave("The tab was hidden. Rejoin when ready."); };

  constructor(private callbacks: Callbacks, private transport: "diagnostic" | "livekit" = "diagnostic", private profile: "local_fixture" | "local_pipeline" = "local_fixture", private participants: FriendId[] = ["mira", "kabir", "anya", "rohan"]) {}

  private trace(code: string) {
    this.callbacks.trace({ ms: Math.round(performance.now() - this.started), code });
  }

  private send(command: Command): void {
    if (this.closed || this.socket?.readyState !== WebSocket.OPEN) return;
    const event = { v: 1, room: this.room, incarnation: this.incarnation,
      id: crypto.randomUUID(), seq: ++this.seq, grant: null, ...command };
    this.socket.send(JSON.stringify(event));
  }

  async join(): Promise<void> {
    try {
      if (!navigator.mediaDevices?.getUserMedia) throw new Error("Open on localhost with microphone access.");
      this.context = new AudioContext({ sampleRate: 24000, latencyHint: "interactive" });
      await this.context.resume();
      if (this.context.sampleRate !== 24000) throw new Error("This diagnostic needs a 24 kHz AudioContext.");
      await this.context.audioWorklet.addModule("/audio/room-processor.js");
      this.node = new AudioWorkletNode(this.context, "room-duplex", {
        numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1],
        channelCount: 1, channelCountMode: "explicit",
      });
      this.output = this.context.createGain();
      this.output.connect(this.context.destination); // All output passes through the managed graph.
      this.node.connect(this.output);
      this.node.port.onmessage = ({ data }) => this.onAudio(data);
      this.stream = await navigator.mediaDevices.getUserMedia({ audio: {
        channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true,
      }, video: false });
      if (this.closed) { this.stream.getTracks().forEach((t) => t.stop()); return; }
      this.source = this.context.createMediaStreamSource(this.stream);
      this.source.connect(this.node); // Worklet observes mic; it never mixes mic into output.
      const response = await fetch(`${apiBase()}/v1/rooms`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ request_id: crypto.randomUUID(), profile: this.profile, transport: this.transport, participants: this.participants }),
        signal: AbortSignal.timeout(6000),
      });
      if (!response.ok) throw new Error(response.status === 409
        ? "One local room is already open. Leave that room, then rejoin."
        : response.status === 503 ? (this.profile === "local_pipeline"
          ? "Install and configure the local AI models first. See the README."
          : "Configure the local LiveKit server first. See the README.")
        : "The local room could not be created.");
      const joined = await response.json();
      this.room = joined.room;
      this.incarnation = joined.incarnation;
      this.joinTicket = joined.token;
      this.fence = new OutputFence(this.incarnation);
      const outputLatency = (this.context as AudioContext & { outputLatency?: number }).outputLatency || 0;
      this.node.port.postMessage({ type: "init", incarnation: this.incarnation,
        transport: this.transport,
        safetySamples: Math.ceil(24000 * (this.context.baseLatency + outputLatency + 0.08)) });
      await new Promise<void>((resolve, reject) => {
        const socket = this.socket = new WebSocket(
          `${apiBase().replace(/^http/, "ws")}/v1/rooms/${this.room}/stream`, "agf.v1",
        );
        socket.binaryType = "arraybuffer";
        const timeout = window.setTimeout(() => reject(new Error("Room join timed out.")), 12000);
        socket.onopen = () => socket.send(JSON.stringify({ type: "authenticate", token: joined.token }));
        socket.onmessage = ({ data }) => {
          try {
            if (data instanceof ArrayBuffer) { this.onPacket(data); return; }
            const event = JSON.parse(data);
            if (event.v !== 1 || event.room !== this.room || event.incarnation !== this.incarnation
                || typeof event.seq !== "number" || event.seq <= this.serverSeq) return;
            this.serverSeq = event.seq;
            this.onServer(event.type, event.grant, event.payload);
            if (event.type === "room.snapshot") {
              this.joinTicket = ""; window.clearTimeout(timeout); resolve();
            }
          } catch {
            this.leave("The audio stream could not be verified. Rejoin to try again.");
            reject(new Error("Invalid room stream."));
          }
        };
        socket.onerror = () => { window.clearTimeout(timeout); reject(new Error("Could not connect to the room API.")); };
        socket.onclose = () => {
          window.clearTimeout(timeout);
          if (!this.closed) {
            this.leave("Connection ended. Rejoin for a fresh room.");
            reject(new Error("Connection ended."));
          }
        };
      });
      if (this.transport === "livekit") {
        this.graph = new PublicationGraph(this.context, this.output, this.fence, this.incarnation,
          (data) => this.onAudio(data));
        this.rtc = new LiveKitConnection(this.graph, this.context,
          () => this.leave("Media connection ended. Rejoin for a fresh room."));
        await this.rtc.connect(joined.media as MediaJoin, this.stream);
        if (this.closed) throw new Error("Room closed while joining.");
        this.trace("webrtc_media_ready");
      }
      this.node.port.postMessage({ type: "capture", enabled: true });
      this.context.onstatechange = () => {
        if (!this.closed && this.context?.state !== "running") {
          this.leave("Audio was suspended. Rejoin to resume.");
        }
      };
      document.addEventListener("visibilitychange", this.visibility);
      this.trace("room_ready");
    } catch (error) {
      this.leave();
      throw error;
    }
  }

  private onPacket(packet: ArrayBuffer) {
    if (this.closed) return;
    if (this.transport !== "diagnostic") throw new Error("unexpected_pcm_transport");
    if (packet.byteLength < 5) throw new Error("short_packet");
    const size = new DataView(packet).getUint32(0, true);
    if (size > 2048 || size + 4 >= packet.byteLength) throw new Error("bad_header");
    const header = JSON.parse(new TextDecoder().decode(packet.slice(4, 4 + size)));
    if (header.v !== 1 || header.rate !== 24000 || !Number.isSafeInteger(header.offset)) {
      throw new Error("bad_media_format");
    }
    if (!this.fence?.accepts(header.grant, header.binding)) {
      this.trace("stale_media_dropped"); return;
    }
    const pcm = packet.slice(4 + size);
    if (pcm.byteLength % 2 || pcm.byteLength > 960) throw new Error("bad_pcm");
    this.node?.port.postMessage({ type: "pcm", ...header, pcm }, [pcm]);
  }

  private onServer(type: string, grant: string | null, p: Record<string, unknown>) {
    if (this.closed) return;
    if (type === "room.snapshot" || type === "room.state") {
      this.callbacks.snapshot(p as unknown as Snapshot);
    } else if (type === "output.grant" && grant && this.fence?.arm(grant)) {
      this.speakers.set(grant, p.speaker as FriendId);
      this.node?.port.postMessage({ type: "arm", grant });
      this.trace("grant_received");
    } else if (type === "output.bind" && grant && typeof p.binding === "string"
               && this.fence?.bind(grant, p.binding)) {
      this.node?.port.postMessage({ type: "bind", grant, binding: p.binding });
      this.graph?.bind(grant, p.binding);
      this.trace("binding_received");
    } else if (type === "output.revoke" && grant) {
      this.fence?.revoke(grant);
      this.node?.port.postMessage({ type: "revoke", grant });
      this.graph?.revoke(grant);
      this.trace("grant_revoked");
    } else if (type === "output.complete" && grant && this.fence?.active === grant) {
      this.node?.port.postMessage({ type: "complete", grant, total: p.total_samples });
      this.trace("production_done_waiting_for_drain");
    } else if (type === "output.caption" && grant && this.fence?.active === grant) {
      const text = [this.captions.get(grant), p.text].filter(Boolean).join(" ");
      this.captions.set(grant, text);
      this.callbacks.bubble({ grant, speaker: p.speaker as FriendId, text, status: "preview" });
    } else if (type === "output.finished" && grant) {
      this.captions.delete(grant);
      this.callbacks.bubble({ grant, speaker: p.speaker as FriendId,
        text: String(p.heard_text || ""), status: p.reason === "drained"
          ? (this.transport === "livekit" ? "uncertain" : "heard") : "cut" });
      this.trace(p.reason === "drained" ? "playback_drained" : "reply_interrupted");
      this.speakers.delete(grant);
    } else if (type === "memory.cleared") {
      this.captions.clear();
      this.callbacks.memoryCleared?.();
    } else if (type === "diagnostic") {
      this.trace(String(p.code));
      if (p.code === "recognition_failed" || p.code === "producer_failed") {
        this.callbacks.notice?.("Local AI is temporarily unavailable. Try again shortly. No external fallback was used.");
      }
    } else if (type === "routing.selected") {
      this.trace(`routing_${p.reason}`);
    }
  }

  private onAudio(data: Record<string, unknown>) {
    if (this.closed) return;
    const grant = data.grant as string | null;
    switch (data.type) {
      case "mic.frame":
        if (this.transport !== "diagnostic") return;
        if (this.socket?.readyState === WebSocket.OPEN) {
          if (this.socket.bufferedAmount > 64_000) {
            this.leave("The connection fell behind. Rejoin to try again."); return;
          }
          this.socket.send(data.pcm as ArrayBuffer);
        }
        break;
      case "mic.level": this.callbacks.level(data.level as number); break;
      case "output.ready":
        this.send({ type: "output.ready", grant, payload: { binding: data.binding as string } });
        this.trace("audio_gate_ready"); break;
      case "output.progress": case "output.drained":
        this.send({ type: data.type, grant, payload: { binding: data.binding as string,
          played_samples: data.played_samples as number,
          confidence: this.transport === "livekit" ? "uncertain" : "render_estimate" } });
        break;
      case "interrupt.candidate":
        this.send({ type: "interrupt.candidate", grant, payload: {
          candidate: data.candidate as string, input_sample: data.input_sample as number,
          played_samples: data.played_samples as number,
        } });
        this.trace("local_gain_duck"); break;
      case "interrupt.confirm":
        if (grant) this.fence?.revoke(grant);
        if (grant) this.graph?.revoke(grant);
        this.callbacks.playback(null);
        this.send({ type: "interrupt.confirm", grant, payload: {
          candidate: data.candidate as string, reason: "sustained_speech",
        } });
        this.trace("local_hard_gate"); break;
      case "interrupt.clear":
        this.send({ type: "interrupt.clear", grant, payload: { candidate: data.candidate as string } });
        this.trace("candidate_cleared"); break;
      case "playback.started":
        if (grant !== this.fence?.active) return;
        this.audibleGrant = grant;
        this.callbacks.playback(this.speakers.get(grant || "") || null);
        if (this.fence?.binding) this.send({ type: "output.started", grant,
          payload: { binding: this.fence.binding } });
        this.trace("first_rendered_signal"); break;
      case "playback.stopped":
        if (this.audibleGrant === grant) {
          this.audibleGrant = null;
          this.callbacks.playback(null);
        }
        break;
      case "playback.blocked":
        if (grant) this.fence?.revoke(grant);
        this.send({ type: "control.stop", grant, payload: {} });
        this.trace("grant_blocked_by_human_onset"); break;
      case "playback.fault": this.stop(); this.trace(String(data.code)); break;
    }
  }

  commit(text: string, friend: FriendId | null = null, mode: "direct" | "round" | "social" | "spectator" = "direct") {
    this.stop();
    this.send({ type: "input.commit", payload: { text, friend, mode } });
  }

  stop() {
    if (this.fence?.active) this.graph?.revoke(this.fence.active);
    this.fence?.stop();
    this.audibleGrant = null;
    this.node?.port.postMessage({ type: "stop" });
    this.callbacks.playback(null);
    this.send({ type: "control.stop", payload: {} });
    this.trace("manual_stop");
  }

  clearMemory() {
    this.stop();
    this.send({ type: "control.clear_memory", payload: {} });
  }

  setMuted(muted: boolean) {
    this.stream?.getAudioTracks().forEach((track) => { track.enabled = !muted; });
    this.node?.port.postMessage({ type: "capture", enabled: !muted });
    this.send({ type: "control.mute", payload: { muted } });
    if (muted) this.callbacks.level(0);
  }

  setVad(enabled: boolean) { this.node?.port.postMessage({ type: "vad", enabled }); }

  leave(reason?: string) {
    if (this.closed) return;
    this.send({ type: "control.end", payload: {} });
    this.closed = true;
    this.rtc?.close(); this.graph?.close();
    this.audibleGrant = null;
    document.removeEventListener("visibilitychange", this.visibility);
    this.fence?.stop();
    this.node?.port.postMessage({ type: "stop" });
    this.stream?.getTracks().forEach((track) => track.stop());
    this.source?.disconnect(); this.node?.disconnect();
    this.output?.disconnect();
    if (this.context) {
      this.context.onstatechange = null;
      if (this.context.state !== "closed") void this.context.close().catch(() => {});
    }
    this.socket?.close();
    if (this.joinTicket && this.room) {
      void fetch(`${apiBase()}/v1/rooms/${this.room}/abandon`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: this.joinTicket }), keepalive: true,
      }).catch(() => {});
      this.joinTicket = "";
    }
    this.captions.clear(); this.speakers.clear();
    this.callbacks.playback(null); this.callbacks.level(0);
    this.callbacks.ended(reason);
  }
}
