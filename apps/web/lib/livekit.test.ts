import { afterEach, describe, expect, it, vi } from "vitest";
import { OutputFence } from "./fence";
import { PublicationGraph } from "./livekit";
import { RoomSession } from "./session";

afterEach(() => vi.unstubAllGlobals());

function graph() {
  vi.stubGlobal("MediaStream", class { constructor(public tracks: any[]) {} });
  const gates: any[] = []; const sources: any[] = [];
  const context = { createMediaStreamSource: vi.fn(() => {
    const source = { connect: vi.fn(), disconnect: vi.fn() }; sources.push(source); return source;
  }) } as unknown as AudioContext;
  const fence = new OutputFence("i");
  const g = new PublicationGraph(context, {} as AudioNode, fence, "i", () => {}, () => {
    const node = { port: { onmessage: null, postMessage: vi.fn() }, connect: vi.fn(), disconnect: vi.fn() };
    gates.push(node); return node as unknown as AudioWorkletNode;
  });
  return { g, fence, gates, sources };
}

describe("publication attachment races", () => {
  it("does not attach early media before its authoritative binding", () => {
    const { g, fence, gates } = graph();
    g.receive("A", { readyState: "live" } as MediaStreamTrack);
    expect(gates.length).toBe(0);
    fence.arm("i:1"); fence.bind("i:1", "A"); g.bind("i:1", "A");
    expect(gates.length).toBe(1);
    expect(gates[0].port.postMessage).toHaveBeenCalledWith({ type: "init", incarnation: "i", grant: "i:1", binding: "A" });
  });
  it("waits for subscription when binding arrives first", () => {
    const { g, fence, gates } = graph();
    fence.arm("i:1"); fence.bind("i:1", "A"); g.bind("i:1", "A");
    expect(gates.length).toBe(0);
    g.receive("A", { readyState: "live" } as MediaStreamTrack);
    expect(gates.length).toBe(1);
  });
  it("never reuses an old SID or gate after revocation", () => {
    const { g, fence, gates, sources } = graph();
    fence.arm("i:1"); fence.bind("i:1", "A"); g.bind("i:1", "A");
    g.receive("A", { readyState: "live" } as MediaStreamTrack);
    fence.revoke("i:1"); g.revoke("i:1");
    fence.arm("i:2"); fence.bind("i:2", "B"); g.bind("i:2", "B");
    g.receive("B", { readyState: "live" } as MediaStreamTrack);
    g.receive("A", { readyState: "live" } as MediaStreamTrack);
    expect(gates.length).toBe(2);
    expect(sources[0].disconnect).toHaveBeenCalledOnce();
    expect(gates[0].port.postMessage).toHaveBeenCalledWith({ type: "close" });
  });
  it("late subscriptions and bindings cannot allocate audio after Leave", () => {
    const { g, fence, gates } = graph(); g.close();
    fence.arm("i:1"); fence.bind("i:1", "A"); g.bind("i:1", "A");
    g.receive("A", { readyState: "live" } as MediaStreamTrack);
    expect(gates.length).toBe(0);
  });
});

it("Stop ends a reply while retaining the WebRTC connection and original microphone", () => {
  const callbacks = { snapshot: vi.fn(), level: vi.fn(), playback: vi.fn(), bubble: vi.fn(),
    trace: vi.fn(), ended: vi.fn() };
  const session: any = new RoomSession(callbacks, "livekit");
  const rtc = { close: vi.fn() }; const stream = { getTracks: vi.fn() };
  session.rtc = rtc; session.stream = stream;
  session.stop();
  expect(rtc.close).not.toHaveBeenCalled(); expect(stream.getTracks).not.toHaveBeenCalled();
});
