import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { runInNewContext } from "node:vm";
import { describe, expect, it } from "vitest";

function setup() {
  const types: Record<string, any> = {};
  class Base {
    messages: any[] = [];
    port = { onmessage: null as any, postMessage: (data: any) => this.messages.push(data) };
  }
  runInNewContext(readFileSync(resolve("public/audio/room-processor.js"), "utf8"), {
    AudioWorkletProcessor: Base, sampleRate: 24000, Int16Array,
    registerProcessor: (name: string, value: any) => { types[name] = value; },
  });
  const owner = new types["room-duplex"]();
  owner.command({ type: "init", incarnation: "i", transport: "livekit", safetySamples: 1920 });
  owner.command({ type: "capture", enabled: true });
  const make = (grant: string, binding: string) => {
    const gate = new types["rtc-publication"]();
    gate.port.onmessage({ data: { type: "init", incarnation: "i", grant, binding } });
    return gate;
  };
  const arm = (grant: string, binding: string) => {
    owner.command({ type: "arm", grant }); owner.command({ type: "bind", grant, binding });
  };
  const render = (node: any, input = 0.5) => {
    const output = new Float32Array(480);
    node.process([[new Float32Array(480).fill(input)]], [[output]]);
    return output;
  };
  return { owner, make, arm, render };
}

describe("immutable WebRTC publication gates on the actual audio thread code", () => {
  it("waits for matching grant plus SID before ready or audible output", () => {
    const { make, arm, render } = setup(); const gate = make("i:1", "A");
    expect(Math.max(...render(gate))).toBe(0);
    expect(gate.messages.length).toBe(0);
    arm("i:1", "wrong-SID"); expect(Math.max(...render(gate))).toBe(0);
  });

  it("old decoder samples stay silent after new grant even if its source remains connected", () => {
    const { make, arm, render, owner } = setup();
    arm("i:1", "A"); const old = make("i:1", "A");
    expect(Math.max(...render(old))).toBe(0.5);
    owner.command({ type: "revoke", grant: "i:1" }); arm("i:2", "B");
    const fresh = make("i:2", "B");
    expect(Math.max(...render(old, 1))).toBe(0);
    expect(Math.max(...render(fresh, 0.2))).toBeCloseTo(0.2);
    // An existing node cannot be rebound to a new SID/grant by delayed main-thread messages.
    old.port.onmessage({ data: { type: "init", incarnation: "i", grant: "i:2", binding: "B" } });
    expect(Math.max(...render(old, 1))).toBe(0);
  });

  it("microphone onset ducks and kills the remote gate with no main-thread message delivery", () => {
    const { make, arm, render, owner } = setup(); arm("i:1", "A"); const gate = make("i:1", "A");
    render(gate);
    for (let i = 0; i < 4; i++) { render(owner, 0.3); render(gate); }
    expect(Math.max(...render(gate))).toBeLessThan(0.05);
    for (let i = 0; i < 6; i++) render(owner, 0.3);
    expect(Math.max(...render(gate))).toBe(0);
    expect(owner.messages.some((m: any) => m.type === "mic.frame")).toBe(false);
    expect(owner.messages.some((m: any) => m.type === "interrupt.confirm")).toBe(true);
  });

  it("end heuristic stays uncertain and irreversibly closes before any late tail", () => {
    const { make, arm, render, owner } = setup(); arm("i:1", "A"); const gate = make("i:1", "A");
    render(gate); owner.command({ type: "complete", grant: "i:1", total: 24000 });
    for (let i = 0; i < 19; i++) render(gate, 0);
    const receipt = gate.messages.find((m: any) => m.type === "output.drained");
    expect(receipt.confidence).toBe("uncertain"); expect(receipt.played_samples).toBe(0);
    expect(Math.max(...render(gate, 1))).toBe(0);
  });
});
