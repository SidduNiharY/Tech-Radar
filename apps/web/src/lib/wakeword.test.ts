import { describe, expect, it, vi } from "vitest";
import {
  OfflineWakeWordEngine,
  SAMPLES_PER_FRAME,
  TARGET_SAMPLE_RATE,
  WAKEWORD_ASSET_PREFIX,
  WAKEWORD_MODEL_PATHS,
  WAKEWORD_WASM_PATHS,
  assertSelfOriginPath,
  configureOfflineOrt,
  type OrtRuntimeLike,
  type OrtSessionLike,
  type OrtTensorLike,
} from "./wakeword";

function makeMockStream(): { stream: MediaStream; stoppedCount: () => number } {
  let stopped = 0;
  const track = {
    stop: () => {
      stopped += 1;
    },
  };
  const stream = {
    getTracks: () => [track],
    getAudioTracks: () => [track],
  } as unknown as MediaStream;
  return { stream, stoppedCount: () => stopped };
}

function makeFakeOrt(classifierScores: number[]): {
  ort: OrtRuntimeLike;
  released: string[];
} {
  const released: string[] = [];
  let createIdx = 0;
  let clfCall = 0;

  class FakeTensor implements OrtTensorLike {
    public readonly data: Float32Array;
    public readonly dims: readonly number[];
    constructor(_type: "float32", data: Float32Array, dims: readonly number[]) {
      this.data = data;
      this.dims = dims;
    }
  }

  const makeSession = (
    kind: "mel" | "emb" | "clf"
  ): OrtSessionLike => ({
    inputNames: ["input"],
    outputNames: ["output"],
    async run() {
      if (kind === "mel") {
        return {
          output: new FakeTensor("float32", new Float32Array(32 * 5).fill(0.2), [
            1,
            5,
            32,
          ]),
        };
      }
      if (kind === "emb") {
        return {
          output: new FakeTensor("float32", new Float32Array(96).fill(0.1), [
            1,
            96,
          ]),
        };
      }
      const nextScore =
        classifierScores[Math.min(clfCall, classifierScores.length - 1)] ?? 0;
      clfCall += 1;
      return {
        output: new FakeTensor("float32", new Float32Array([nextScore]), [1, 1]),
      };
    },
    release() {
      released.push(kind);
    },
  });

  const ort: OrtRuntimeLike = {
    env: {
      wasm: {},
    },
    Tensor: FakeTensor,
    InferenceSession: {
      async create() {
        createIdx += 1;
        if (createIdx === 1) return makeSession("mel");
        if (createIdx === 2) return makeSession("emb");
        return makeSession("clf");
      },
    },
  };

  return { ort, released };
}

describe("Offline onnxruntime-web WakeWord Engine (SEC-28, SEC-47)", () => {
  it("keeps all default WASM and ONNX paths strictly on same-origin /models/wakeword/", () => {
    expect(assertSelfOriginPath(WAKEWORD_ASSET_PREFIX)).toBe("/models/wakeword/");
    expect(assertSelfOriginPath(WAKEWORD_WASM_PATHS.wasm)).toBe(
      "/models/wakeword/ort-wasm-simd-threaded.wasm"
    );
    expect(assertSelfOriginPath(WAKEWORD_WASM_PATHS.mjs)).toBe(
      "/models/wakeword/ort-wasm-simd-threaded.mjs"
    );
    for (const p of Object.values(WAKEWORD_MODEL_PATHS)) {
      expect(assertSelfOriginPath(p)).toMatch(/^\/models\/wakeword\/[a-z0-9_.]+\.onnx$/);
    }
  });

  it("rejects external remote, protocol-relative, traversal, or relative paths", () => {
    const disallowed = [
      "https://external-assets.example/npm/onnxruntime-web/dist/ort-wasm.wasm",
      "https://remote-pkg.example/onnxruntime-web/dist/ort.min.js",
      "//evil.example/models/hey_jarvis.onnx",
      "/\\evil.example/models/hey_jarvis.onnx",
      "http://127.0.0.1:9000/hey_jarvis.onnx",
      "/models/../secrets/api_service_token",
      "models/wakeword/hey_jarvis.onnx",
      "",
    ];
    for (const bad of disallowed) {
      expect(() => assertSelfOriginPath(bad)).toThrow(/same-origin \('self'\)/i);
    }
  });

  it("locks ort.env.wasm strictly to same-origin path with single-thread non-proxy execution", () => {
    const { ort } = makeFakeOrt([0]);
    const prefix = configureOfflineOrt(ort, "/models/wakeword");
    expect(prefix).toBe("/models/wakeword/");
    expect(ort.env.wasm.wasmPaths).toBe("/models/wakeword/");
    expect(ort.env.wasm.numThreads).toBe(1);
    expect(ort.env.wasm.proxy).toBe(false);
    expect(ort.env.logLevel).toBe("error");

    expect(() =>
      configureOfflineOrt(ort, "https://external-assets.example/onnxruntime-web/dist/")
    ).toThrow(/same-origin/i);
  });

  it("falls back gracefully without crashing when model files are not downloaded yet (404 or HTML fallback)", async () => {
    const ortLoader = vi.fn();
    const fallbackReasons: string[] = [];
    const states: string[] = [];

    const missingFetch = vi.fn(async () => new Response("Not Found", { status: 404 }));
    const engine = new OfflineWakeWordEngine({
      fetchImpl: missingFetch as unknown as typeof fetch,
      ortLoader,
      onFallback: (reason) => fallbackReasons.push(reason),
      onListeningStateChange: (s) => states.push(s),
    });

    const { stream, stoppedCount } = makeMockStream();
    const status = await engine.start(stream);

    expect(status).toBe("models_unavailable");
    expect(engine.status).toBe("models_unavailable");
    expect(fallbackReasons).toHaveLength(1);
    expect(fallbackReasons[0]).toContain("/models/wakeword/*.onnx");
    expect(ortLoader).not.toHaveBeenCalled();

    engine.stop();
    expect(stoppedCount()).toBe(1);
    expect(states).toEqual(["wake", "off"]);

    // Also verify SPA HTML fallback response is rejected safely
    const htmlFetch = vi.fn(
      async () =>
        new Response("<!doctype html><html><body>404</body></html>", {
          status: 200,
          headers: { "Content-Type": "text/html" },
        })
    );
    const htmlEngine = new OfflineWakeWordEngine({
      fetchImpl: htmlFetch as unknown as typeof fetch,
      ortLoader,
    });
    expect(await htmlEngine.ensureModelsLoaded()).toBe(false);
    expect(htmlEngine.status).toBe("models_unavailable");
  });

  it("runs 3-stage offline ONNX inference, fires on consecutive hits, and releases sessions on stop", async () => {
    const { ort, released } = makeFakeOrt([0.2, 0.72, 0.84]);
    const dummyOnnxBytes = new Uint8Array(64).fill(0x08);
    const requestedUrls: string[] = [];

    const okFetch = vi.fn(async (input: RequestInfo | URL) => {
      requestedUrls.push(String(input));
      return new Response(dummyOnnxBytes, {
        status: 200,
        headers: { "Content-Type": "application/octet-stream" },
      });
    });

    let wakeCount = 0;
    let listeningState = "off";
    const engine = new OfflineWakeWordEngine({
      threshold: 0.5,
      consecutive: 2,
      cooldownMs: 500,
      fetchImpl: okFetch as unknown as typeof fetch,
      ortLoader: async () => ort,
      onWake: () => {
        wakeCount += 1;
      },
      onListeningStateChange: (next) => {
        listeningState = next;
      },
    });

    const { stream, stoppedCount } = makeMockStream();
    const status = await engine.start(stream);
    expect(status).toBe("ready");
    expect(listeningState).toBe("wake");
    expect(requestedUrls).toEqual([
      "/models/wakeword/melspectrogram.onnx",
      "/models/wakeword/embedding_model.onnx",
      "/models/wakeword/hey_jarvis_v0.1.onnx",
    ]);
    expect(ort.env.wasm.wasmPaths).toBe("/models/wakeword/");

    // Feed 3 frames (3 * 1280 samples @ 16 kHz) -> scores [0.2, 0.72, 0.84] -> triggers wake!
    const threeFrames = new Float32Array(SAMPLES_PER_FRAME * 3).fill(0.15);
    const scores = await engine.processAudioSamples(threeFrames, TARGET_SAMPLE_RATE);
    expect(scores).toHaveLength(3);
    expect(scores[0]).toBeCloseTo(0.2, 3);
    expect(scores[1]).toBeCloseTo(0.72, 3);
    expect(scores[2]).toBeCloseTo(0.84, 3);
    expect(wakeCount).toBe(1);
    expect(listeningState).toBe("stream");

    // Pausing halts inference while Jarvis speaks
    engine.pause();
    expect(
      await engine.processAudioSamples(
        new Float32Array(SAMPLES_PER_FRAME).fill(0.2),
        TARGET_SAMPLE_RATE
      )
    ).toEqual([]);
    engine.resume();

    engine.stop();
    expect(stoppedCount()).toBe(1);
    expect(listeningState).toBe("off");
    expect(released.sort()).toEqual(["clf", "emb", "mel"]);
  });
});
