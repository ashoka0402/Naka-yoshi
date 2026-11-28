import type { RemoteAudioTrack, RemoteTrackPublication, RemoteParticipant, Room } from "livekit-client";
import { OutputFence } from "./fence";

export type MediaJoin = { url: string; token: string; human_identity: string; worker_identity: string };

/** Each immutable SID gets its own immutable audio-thread gate. Never reuse an input sink. */
export class PublicationGraph {
  private tracks = new Map<string, MediaStreamTrack>();
  private retired = new Set<string>();
  private closed = false;
  private nodes = new Map<string, { source: MediaStreamAudioSourceNode; gate: AudioWorkletNode }>();
  private expected: { grant: string; sid: string } | null = null;
  constructor(private context: AudioContext, private output: AudioNode, private fence: OutputFence,
              private incarnation: string, private onMessage: (data: Record<string, unknown>) => void,
              private createGate = () => new AudioWorkletNode(context, "rtc-publication", {
                numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1],
              })) {}

  receive(sid: string, track: MediaStreamTrack) {
    if (this.closed) return;
    if (this.retired.has(sid)) return;
    if (this.retired.size >= 1024) throw new Error("room_track_limit");
    if (this.tracks.has(sid) && this.tracks.get(sid) !== track) throw new Error("publication_reused");
    if (this.tracks.size >= 4 && !this.tracks.has(sid)) throw new Error("track_limit");
    this.tracks.set(sid, track);
    this.attach();
  }

  bind(grant: string, sid: string) {
    if (this.closed) return;
    if (!this.fence.accepts(grant, sid)) return;
    if (this.expected && this.expected.grant !== grant) this.remove(this.expected.sid);
    this.expected = { grant, sid };
    this.attach();
  }

  private attach() {
    const e = this.expected;
    if (!e || !this.fence.accepts(e.grant, e.sid) || this.nodes.has(e.sid)) return;
    const track = this.tracks.get(e.sid);
    if (!track || track.readyState === "ended") return;
    const source = this.context.createMediaStreamSource(new MediaStream([track]));
    const gate = this.createGate();
    gate.port.onmessage = ({ data }) => this.onMessage(data);
    gate.port.postMessage({ type: "init", incarnation: this.incarnation, grant: e.grant, binding: e.sid });
    source.connect(gate);
    gate.connect(this.output);
    this.nodes.set(e.sid, { source, gate });
  }

  revoke(grant: string) {
    if (this.expected?.grant !== grant) return;
    const sid = this.expected.sid;
    this.expected = null;
    this.remove(sid);
  }

  remove(sid: string) {
    this.retired.add(sid);
    const node = this.nodes.get(sid);
    node?.gate.port.postMessage({ type: "close" });
    node?.source.disconnect(); node?.gate.disconnect();
    this.nodes.delete(sid); this.tracks.delete(sid);
  }

  close() {
    this.closed = true;
    this.expected = null;
    for (const sid of this.nodes.keys()) this.remove(sid);
    this.tracks.clear();
  }
}

export class LiveKitConnection {
  private room: Room | null = null;
  private closing = false;
  constructor(private graph: PublicationGraph, private context: AudioContext, private failure: () => void) {}

  async connect(join: MediaJoin, stream: MediaStream) {
    const { Room, RoomEvent, Track } = await import("livekit-client");
    if (this.closing) throw new Error("room_closed");
    // Supplying our context avoids an SDK-owned second context. No track is attached to HTML audio.
    const room = this.room = new Room({ webAudioMix: { audioContext: this.context } });
    const subscribe = (publication: RemoteTrackPublication, participant: RemoteParticipant) => {
      if (this.closing) return;
      if (participant.identity === join.worker_identity && publication.kind === Track.Kind.Audio) {
        publication.setSubscribed(true);
      }
    };
    room.on(RoomEvent.TrackPublished, subscribe);
    room.on(RoomEvent.TrackSubscribed, (track, publication, participant) => {
      if (this.closing || participant.identity !== join.worker_identity || track.kind !== Track.Kind.Audio) {
        publication.setSubscribed(false); return;
      }
      try { this.graph.receive(publication.trackSid, (track as RemoteAudioTrack).mediaStreamTrack); }
      catch { this.failure(); }
    });
    room.on(RoomEvent.TrackUnsubscribed, (_track, publication) => this.graph.remove(publication.trackSid));
    room.on(RoomEvent.Reconnecting, () => { if (!this.closing) this.failure(); });
    room.on(RoomEvent.Disconnected, () => { if (!this.closing) this.failure(); });
    room.on(RoomEvent.ParticipantDisconnected, (participant) => {
      if (participant.identity === join.worker_identity && !this.closing) this.failure();
    });
    await room.connect(join.url, join.token, { autoSubscribe: false });
    if (this.closing) { await room.disconnect(); throw new Error("room_closed"); }
    if (room.localParticipant.identity !== join.human_identity
        || !room.remoteParticipants.has(join.worker_identity)) throw new Error("worker_unavailable");
    for (const participant of room.remoteParticipants.values()) {
      for (const publication of participant.trackPublications.values()) subscribe(publication, participant);
    }
    // Publish the already-permitted original capture. Never call createLocalAudioTrack/getUserMedia again.
    await room.localParticipant.publishTrack(stream.getAudioTracks()[0], { source: Track.Source.Microphone });
  }

  close() {
    this.closing = true;
    this.graph.close();
    void this.room?.disconnect().catch(() => {});
  }
}
