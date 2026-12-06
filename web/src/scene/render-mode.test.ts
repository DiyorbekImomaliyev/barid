import { describe, expect, it } from "vitest";

import { classify } from "@/scene/render-mode";

describe("how the 3D views draw", () => {
  it("calls WebGL on the processor software, by the renderer's own name", () => {
    for (const name of [
      "ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (LLVM 10.0.0) (0x0000C0DE)), SwiftShader driver)",
      "Google SwiftShader",
      "llvmpipe (LLVM 15.0.7, 256 bits)",
      "ANGLE (Microsoft, Microsoft Basic Render Driver Direct3D11 vs_5_0 ps_5_0, D3D11)",
      "Software Rasterizer",
    ])
      expect(classify(name, null), name).toBe("software");
  });

  it("keeps full quality on a named graphics card, whatever the second signal says", () => {
    for (const name of ["ANGLE (Apple, ANGLE Metal Renderer: Apple M2, Unspecified Version)", "ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 Direct3D11 vs_5_0 ps_5_0, D3D11)", "Apple GPU"]) {
      expect(classify(name, null), name).toBe("full");
      expect(classify(name, true), name).toBe("full");
    }
  });

  it("asks the browser only when the name is masked, and is full when unsure", () => {
    expect(classify("WebKit WebGL", true)).toBe("software");
    expect(classify("", true)).toBe("software");
    expect(classify("WebKit WebGL", false)).toBe("full");
    expect(classify("Mozilla", null)).toBe("full");
  });
});
