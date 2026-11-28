import { describe, expect, it } from "vitest";
import { OutputFence } from "./fence";

describe("independent output fence", () => {
  it("tombstones a revoke arriving before grant or bind", () => {
    const fence = new OutputFence("i");
    fence.revoke("i:1");
    expect(fence.arm("i:1")).toBe(false);
    expect(fence.bind("i:1", "A")).toBe(false);
    expect(fence.arm("i:2")).toBe(true);
    expect(fence.bind("i:2", "B")).toBe(true);
    fence.revoke("i:1");
    expect(fence.accepts("i:2", "B")).toBe(true);
    expect(fence.accepts("i:1", "A")).toBe(false);
  });
  it("rejects old workers, duplicate grants, and publication reuse", () => {
    const fence = new OutputFence("new");
    expect(fence.arm("old:99")).toBe(false);
    expect(fence.arm("new:1")).toBe(true);
    expect(fence.bind("new:1", "A")).toBe(true);
    expect(fence.bind("new:1", "B")).toBe(false);
    fence.stop();
    expect(fence.arm("new:1")).toBe(false);
    expect(fence.accepts("new:1", "A")).toBe(false);
  });
});
