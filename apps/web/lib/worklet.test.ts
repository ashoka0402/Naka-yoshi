import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { runInNewContext } from "node:vm";
import { describe, expect, it } from "vitest";

type Message = Record<string, any>;
function worklet() {
  const messages: Message[] = [];
  let Processor: any;
  class Base { port = { onmessage: null, postMessage: (data: Message) => messages.push(data) }; }
  runInNewContext(readFileSync(resolve("public/audio/room-processor.js"), "utf8"), {
    AudioWorkletProcessor: Base, sampleRate: 24000, Int16Array,
    registerProcessor: (name: string, value: any) => { if (name === "room-duplex") Processor = value; },
  });
  const p = new Processor();
  p.command({ type: "init", incarnation: "i", safetySamples: 1920 });
  p.command({ type: "capture", enabled: true });
  function render(mic = 0, frames = 1) {
    let output = new Float32Array(480);
    for (let i = 0; i < frames; i++) {
      output = new Float32Array(480);
      p.process([[new Float32Array(480).fill(mic)]], [[output]]);
    }
    return output;
  }
  function arm(grant = "i:1", amplitude = 16000) {
    p.command({ type: "arm", grant });
    p.command({ type: "bind", grant, binding: grant + "-track" });
    for (let offset = 0; offset < 24000; offset += 480) {
      p.command({ type: "pcm", grant, binding: grant + "-track", offset,
        pcm: new Int16Array(480).fill(amplitude).buffer });
    }
  }
  return { p, messages, render, arm };
}

describe("actual AudioWorklet processor", () => {
  it("never echoes microphone samples into the output", () => {
    const { render } = worklet();
    expect([...render(0.8, 1)].every((x) => x === 0)).toBe(true);
  });

  it("ducks then hard-closes on sustained input, keeping capture alive", () => {
    const { arm, render, messages } = worklet();
    arm(); render(0, 10);
    const ducked = render(0.3, 4);
    expect(Math.max(...ducked)).toBeLessThan(0.05);
    const stopped = render(0.3, 6);
    expect([...stopped].every((x) => x === 0)).toBe(true);
    const before = messages.filter((m) => m.type === "mic.frame").length;
    render(0.3, 3);
    expect(messages.filter((m) => m.type === "mic.frame").length).toBeGreaterThan(before);
    expect(messages.some((m) => m.type === "interrupt.confirm")).toBe(true);
  });

  it("allows a short noise candidate to clear while the same grant survives", () => {
    const { arm, render, messages, p } = worklet();
    arm(); render(0, 5); render(0.3, 3); render(0, 5);
    expect(messages.some((m) => m.type === "interrupt.clear")).toBe(true);
    expect(messages.some((m) => m.type === "interrupt.confirm")).toBe(false);
    expect(p.reply.grant).toBe("i:1");
    expect(Math.max(...render(0))).toBeGreaterThan(0.4);
  });

  it("cannot restore a tombstone after false-clear or late media", () => {
    const { arm, render, p } = worklet();
    arm(); render(0.3, 10); render(0, 5);
    arm("i:1");
    expect(p.reply).toBeNull();
    expect([...render()].every((x) => x === 0)).toBe(true);
    arm("i:2", 8000);
    p.command({ type: "pcm", grant: "i:1", binding: "i:1-track", offset: 0,
      pcm: new Int16Array(480).fill(32000).buffer });
    expect(Math.max(...render())).toBeCloseTo(8000 / 32768);
  });

  it("rejects revoke-before-bind and a stale revoke after a newer grant", () => {
    const { arm, render, p } = worklet();
    p.command({ type: "revoke", grant: "i:1" }); arm("i:1");
    expect(p.reply).toBeNull();
    arm("i:2"); p.command({ type: "revoke", grant: "i:1" });
    expect(Math.max(...render())).toBeGreaterThan(0.4);
  });

  it("blocks a new grant that crosses human onset in flight", () => {
    const { arm, render, p, messages } = worklet();
    render(0.3, 3); arm("i:1");
    expect(p.reply).toBeNull();
    expect(messages.some((m) => m.type === "playback.blocked")).toBe(true);
    expect([...render()].every((x) => x === 0)).toBe(true);
  });

  it("fails closed on an out-of-order media offset", () => {
    const { arm, p, messages, render } = worklet(); arm();
    p.command({ type: "pcm", grant: "i:1", binding: "i:1-track", offset: 0,
      pcm: new Int16Array(480).buffer });
    expect(p.reply).toBeNull();
    expect(messages.some((m) => m.type === "playback.fault")).toBe(true);
    expect([...render()].every((x) => x === 0)).toBe(true);
  });
});
