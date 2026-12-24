/**
 * TechRadar Brain - Offline Same-Origin (`'self'`) `onnxruntime-web` Wake-Word Engine
 * (Phase 12 Task 6, SEC-28, SEC-47, D45).
 *
 * Security invariants:
 * 1. Strictly ZERO third-party remote asset URLs (`http://`, `https://`, `//`).
 * 2. Every WASM and ONNX asset path is validated by `assertSelfOriginPath` before access.
 * 3. `ort.env.wasm` is locked to same-origin `/models/wakeword/`, `numThreads = 1`, `proxy = false`
 *    so inference runs 100% offline under strict `script-src 'self' 'nonce-...'` CSP without `unsafe-eval`.
 * 4. Graceful fallback (`status = "models_unavailable"`) when `.onnx` model files have not been
 *    downloaded into `public/models/wakeword/` yet — never crashes the UI or leaks unhandled errors.
 */

import {
  WakeWordDetector,
  shouldFire,
  type WakeWordDetectorOptions,
} from "./wakeword/detector";
import {
  FRAME_DURATION_MS,
  SAMPLES_PER_FRAME,
  TARGET_SAMPLE_RATE,
  framesFrom,
} from "./wakeword/frames";

export {
  FRAME_DURATION_MS,
  SAMPLES_PER_FRAME,
  TARGET_SAMPLE_RATE,
  WakeWordDetector,
  framesFrom,
  shouldFire,
  type WakeWordDetectorOptions,
};

export const WAKEWORD_ASSET_PREFIX = "/models/wakeword/" as const;

export const WAKEWORD_WASM_PATHS = {
  wasm: "/models/wakeword/ort-wasm-simd-threaded.wasm",
  mjs: "/models/wakeword/ort-wasm-simd-threaded.mjs",
} as const;

export const WAKEWORD_MODEL_PATHS = {
  melspectrogram: "/models/wakeword/melspectrogram.onnx",
  embedding: "/models/wakeword/embedding_model.onnx",
  classifier: "/models/wakeword/hey_jarvis_v0.1.onnx",
} as const;

export type WakeWordModelPaths = {
  melspectrogram: string;
  embedding: string;
  classifier: string;
};

export type WakeWordEngineStatus =
  | "idle"
  | "loading"
  | "ready"
  | "models_unavailable"
  | "error";

export interface OrtTensorLike {
  readonly data: Float32Array | Int32Array | Uint8Array | ArrayLike<number>;
  readonly dims: readonly number[];
}

export interface OrtSessionLike {
  readonly inputNames: readonly string[];
  readonly outputNames: readonly string[];
  run(feeds: Record<string, OrtTensorLike>): Promise<Record<string, OrtTensorLike>>;
  release?: () => Promise<void> | void;
}

export interface OrtRuntimeLike {
  env: {
    logLevel?: "verbose" | "info" | "warning" | "error" | "fatal";
    wasm: {
      wasmPaths?: string | { wasm?: string; mjs?: string };
      numThreads?: number;
      proxy?: boolean;
      simd?: boolean | "fixed" | "relaxed";
    };
  };
  Tensor: new (
    type: "float32",
    data: Float32Array,
    dims: readonly number[]
  ) => OrtTensorLike;
  InferenceSession: {
    create(
      buffer: Uint8Array,
      options?: {
        executionProviders?: readonly string[];
        graphOptimizationLevel?:
          | "disabled"
          | "basic"
          | "extended"
          | "layout"
          | "all";
      }
    ): Promise<OrtSessionLike>;
  };
}

/**
 * Enforces that an asset path is strictly same-origin (`'self'`), rejecting
 * external URLs, protocol-relative URLs, data/blob URIs, traversal, and control chars.
 */
export function assertSelfOriginPath(rawPath: string): string {
  const trimmed = (rawPath ?? "").trim();
  if (!trimmed || !trimmed.startsWith("/")) {
    throw new Error(
      "Wake-word asset paths must strictly stay on same-origin ('self')"
    );
  }
  if (
    trimmed.startsWith("//") ||
    trimmed.startsWith("/\\") ||
    trimmed.includes("://") ||
    trimmed.includes("..") ||
    trimmed.includes("\\") ||
    /[\x00-\x1f\x7f]/.test(trimmed)
  ) {
    throw new Error(
      "Wake-word asset paths must strictly stay on same-origin ('self')"
    );
  }
  return trimmed;
}

/**
 * Locks `onnxruntime-web` WebAssembly flags to same-origin (`'self'`), single-thread,
 * non-proxied execution so zero external CDN scripts or worker URLs are ever fetched.
 */
export function configureOfflineOrt(
  ort: OrtRuntimeLike,
  wasmBasePath: string = WAKEWORD_ASSET_PREFIX
): string {
  const cleanPrefix = assertSelfOriginPath(wasmBasePath);
  const normalizedPrefix = cleanPrefix.endsWith("/")
    ? cleanPrefix
    : `${cleanPrefix}/`;

  assertSelfOriginPath(`${normalizedPrefix}ort-wasm-simd-threaded.wasm`);
  assertSelfOriginPath(`${normalizedPrefix}ort-wasm-simd-threaded.mjs`);

  ort.env.logLevel = "error";
  ort.env.wasm.wasmPaths = normalizedPrefix;
  ort.env.wasm.numThreads = 1;
  ort.env.wasm.proxy = false;

  return normalizedPrefix;
}

async function fetchSameOriginModelBytes(
  path: string,
  fetchFn: typeof fetch
): Promise<Uint8Array | null> {
  const safePath = assertSelfOriginPath(path);
  let response: Response;
  try {
    response = await fetchFn(safePath, {
      method: "GET",
      credentials: "same-origin",
      cache: "no-cache",
    });
  } catch {
    return null;
  }

  if (!response.ok) {
    return null;
  }

  const contentType = (response.headers.get("content-type") ?? "").toLowerCase();
  if (contentType.includes("text/html")) {
    return null;
  }

  try {
    const bytes = new Uint8Array(await response.arrayBuffer());
    return bytes.byteLength >= 16 ? bytes : null;
  } catch {
    return null;
  }
}

async function defaultOrtLoader(): Promise<OrtRuntimeLike> {
  const mod = await import("onnxruntime-web/wasm");
  return mod as unknown as OrtRuntimeLike;
}

export interface OfflineWakeWordEngineOptions extends WakeWordDetectorOptions {
  wasmBasePath?: string;
  modelPaths?: Partial<WakeWordModelPaths>;
  fetchImpl?: typeof fetch;
  ortLoader?: () => Promise<OrtRuntimeLike>;
  onStatusChange?: (status: WakeWordEngineStatus, detail?: string) => void;
  onFallback?: (reason: string) => void;
}

interface LoadedWakeSessions {
  ort: OrtRuntimeLike;
  mel: OrtSessionLike;
  embedding: OrtSessionLike;
  classifier: OrtSessionLike;
}

const MEL_BINS = 32;
const MEL_WINDOW_FRAMES = 76;
const EMBEDDING_DIM = 96;
const EMBEDDING_WINDOW = 16;

export class OfflineWakeWordEngine {
  private readonly detector: WakeWordDetector;
  private readonly wasmBasePath: string;
  private readonly modelPaths: WakeWordModelPaths;
  private readonly fetchImpl?: typeof fetch;
  private readonly ortLoader: () => Promise<OrtRuntimeLike>;
  private readonly onStatusChange?: (
    status: WakeWordEngineStatus,
    detail?: string
  ) => void;
  private readonly onFallback?: (reason: string) => void;

  private engineStatus: WakeWordEngineStatus = "idle";
  private sessions: LoadedWakeSessions | null = null;
  private audioCtx: AudioContext | null = null;
  private melHistory: Float32Array[] = [];
  private embeddingHistory: Float32Array[] = [];

  constructor(options: OfflineWakeWordEngineOptions = {}) {
    this.wasmBasePath = assertSelfOriginPath(
      options.wasmBasePath ?? WAKEWORD_ASSET_PREFIX
    );
    this.modelPaths = {
      melspectrogram: assertSelfOriginPath(
        options.modelPaths?.melspectrogram ?? WAKEWORD_MODEL_PATHS.melspectrogram
      ),
      embedding: assertSelfOriginPath(
        options.modelPaths?.embedding ?? WAKEWORD_MODEL_PATHS.embedding
      ),
      classifier: assertSelfOriginPath(
        options.modelPaths?.classifier ?? WAKEWORD_MODEL_PATHS.classifier
      ),
    };
    this.fetchImpl = options.fetchImpl;
    this.ortLoader = options.ortLoader ?? defaultOrtLoader;
    this.onStatusChange = options.onStatusChange;
    this.onFallback = options.onFallback;

    this.detector = new WakeWordDetector({
      threshold: options.threshold,
      consecutive: options.consecutive,
      cooldownMs: options.cooldownMs,
      onWake: options.onWake,
      onListeningStateChange: options.onListeningStateChange,
    });
  }

  public get status(): WakeWordEngineStatus {
    return this.engineStatus;
  }

  public get running(): boolean {
    return this.detector.running;
  }

  public get paused(): boolean {
    return this.detector.paused;
  }

  private setStatus(next: WakeWordEngineStatus, detail?: string): void {
    this.engineStatus = next;
    this.onStatusChange?.(next, detail);
  }

  /**
   * Loads same-origin `.onnx` models and initializes offline `onnxruntime-web` sessions.
   * Returns `false` and enters `"models_unavailable"` fallback cleanly if models are missing.
   */
  public async ensureModelsLoaded(): Promise<boolean> {
    if (this.sessions) {
      return true;
    }

    const fetchFn =
      this.fetchImpl ?? (typeof fetch === "function" ? fetch : undefined);
    if (!fetchFn) {
      const reason = "Browser fetch API unavailable for local wake-word models.";
      this.setStatus("models_unavailable", reason);
      this.onFallback?.(reason);
      return false;
    }

    this.setStatus("loading");

    const [melBytes, embBytes, clfBytes] = await Promise.all([
      fetchSameOriginModelBytes(this.modelPaths.melspectrogram, fetchFn),
      fetchSameOriginModelBytes(this.modelPaths.embedding, fetchFn),
      fetchSameOriginModelBytes(this.modelPaths.classifier, fetchFn),
    ]);

    if (!melBytes || !embBytes || !clfBytes) {
      const reason =
        "Local wake-word models (/models/wakeword/*.onnx) are not installed yet. Tap the orb or send a text turn.";
      this.setStatus("models_unavailable", reason);
      this.onFallback?.(reason);
      return false;
    }

    try {
      const ort = await this.ortLoader();
      configureOfflineOrt(ort, this.wasmBasePath);

      const sessionOpts = {
        executionProviders: ["wasm"] as const,
        graphOptimizationLevel: "basic" as const,
      };
      const [mel, embedding, classifier] = await Promise.all([
        ort.InferenceSession.create(melBytes, sessionOpts),
        ort.InferenceSession.create(embBytes, sessionOpts),
        ort.InferenceSession.create(clfBytes, sessionOpts),
      ]);

      this.sessions = { ort, mel, embedding, classifier };
      this.melHistory = [];
      this.embeddingHistory = [];
      this.setStatus("ready");
      return true;
    } catch (err) {
      const reason =
        err instanceof Error
          ? `Wake-word ONNX runtime unavailable (${err.message}). Falling back to tap-to-talk.`
          : "Wake-word ONNX runtime unavailable. Falling back to tap-to-talk.";
      this.sessions = null;
      this.setStatus("models_unavailable", reason);
      this.onFallback?.(reason);
      return false;
    }
  }

  /**
   * Starts local wake-word evaluation on `stream` without transmitting audio over the network.
   */
  public async start(stream: MediaStream): Promise<WakeWordEngineStatus> {
    this.detector.start(stream);
    this.melHistory = [];
    this.embeddingHistory = [];

    const loaded = await this.ensureModelsLoaded();
    if (!loaded || !this.detector.running) {
      return this.engineStatus;
    }

    if (typeof AudioContext !== "undefined") {
      try {
        const ctx = new AudioContext({ sampleRate: TARGET_SAMPLE_RATE });
        this.audioCtx = ctx;
        const source = ctx.createMediaStreamSource(stream);
        const processor = ctx.createScriptProcessor(2048, 1, 1);
        const silentGain = ctx.createGain();
        silentGain.gain.value = 0;

        processor.onaudioprocess = (ev) => {
          if (!this.detector.running || this.detector.paused) return;
          const input = ev.inputBuffer.getChannelData(0);
          const copy = new Float32Array(input.length);
          copy.set(input);
          void this.processAudioSamples(copy, ev.inputBuffer.sampleRate);
        };

        source.connect(processor);
        processor.connect(silentGain);
        silentGain.connect(ctx.destination);
      } catch {
        // Headless or mock MediaStream without real audio tracks stays cleanly in ready state
      }
    }

    return this.engineStatus;
  }

  /**
   * Processes raw float32 PCM samples through 16 kHz 80 ms framing and the 3-stage
   * openWakeWord ONNX pipeline, feeding each resulting confidence score into `WakeWordDetector`.
   */
  public async processAudioSamples(
    samples: Float32Array,
    sampleRate: number = TARGET_SAMPLE_RATE
  ): Promise<number[]> {
    if (!this.detector.running || this.detector.paused || !this.sessions) {
      return [];
    }

    const frames = framesFrom(samples, sampleRate);
    if (frames.length === 0) {
      return [];
    }

    const { ort, mel, embedding, classifier } = this.sessions;
    const scores: number[] = [];

    for (const frame of frames) {
      if (!this.detector.running || this.detector.paused) {
        break;
      }

      const pcmFloat = new Float32Array(frame.length);
      for (let i = 0; i < frame.length; i++) {
        pcmFloat[i] = frame[i];
      }

      const melInputName = mel.inputNames[0] ?? "input";
      const melOutMap = await mel.run({
        [melInputName]: new ort.Tensor("float32", pcmFloat, [1, frame.length]),
      });
      const melOutTensor = melOutMap[mel.outputNames[0] ?? Object.keys(melOutMap)[0]];
      if (!melOutTensor) continue;

      const rawMel = Float32Array.from(Array.from(melOutTensor.data as ArrayLike<number>));
      const melSteps = Math.max(1, Math.floor(rawMel.length / MEL_BINS));
      for (let step = 0; step < melSteps; step++) {
        const slice = new Float32Array(MEL_BINS);
        for (let b = 0; b < MEL_BINS; b++) {
          const val = rawMel[step * MEL_BINS + b] ?? 0;
          slice[b] = val / 10.0 + 2.0;
        }
        this.melHistory.push(slice);
        if (this.melHistory.length > MEL_WINDOW_FRAMES) {
          this.melHistory.shift();
        }
      }

      const melWindow = new Float32Array(MEL_WINDOW_FRAMES * MEL_BINS);
      const melPad = Math.max(0, MEL_WINDOW_FRAMES - this.melHistory.length);
      for (let idx = 0; idx < this.melHistory.length; idx++) {
        melWindow.set(this.melHistory[idx], (melPad + idx) * MEL_BINS);
      }

      const embInputName = embedding.inputNames[0] ?? "input_1";
      const embOutMap = await embedding.run({
        [embInputName]: new ort.Tensor("float32", melWindow, [
          1,
          MEL_WINDOW_FRAMES,
          MEL_BINS,
          1,
        ]),
      });
      const embOutTensor =
        embOutMap[embedding.outputNames[0] ?? Object.keys(embOutMap)[0]];
      if (!embOutTensor) continue;

      const embVec = new Float32Array(EMBEDDING_DIM);
      const embArr = Array.from(embOutTensor.data as ArrayLike<number>);
      for (let i = 0; i < EMBEDDING_DIM; i++) {
        embVec[i] = embArr[i] ?? 0;
      }
      this.embeddingHistory.push(embVec);
      if (this.embeddingHistory.length > EMBEDDING_WINDOW) {
        this.embeddingHistory.shift();
      }

      const clfWindow = new Float32Array(EMBEDDING_WINDOW * EMBEDDING_DIM);
      const embPad = Math.max(0, EMBEDDING_WINDOW - this.embeddingHistory.length);
      for (let idx = 0; idx < this.embeddingHistory.length; idx++) {
        clfWindow.set(this.embeddingHistory[idx], (embPad + idx) * EMBEDDING_DIM);
      }

      const clfInputName = classifier.inputNames[0] ?? "onnx::Flatten_0";
      const clfOutMap = await classifier.run({
        [clfInputName]: new ort.Tensor("float32", clfWindow, [
          1,
          EMBEDDING_WINDOW,
          EMBEDDING_DIM,
        ]),
      });
      const clfOutTensor =
        clfOutMap[classifier.outputNames[0] ?? Object.keys(clfOutMap)[0]];
      const rawScore = Number(
        (clfOutTensor?.data as ArrayLike<number> | undefined)?.[0] ?? 0
      );
      const clampedScore = Number.isFinite(rawScore)
        ? Math.max(0, Math.min(1, rawScore))
        : 0;

      scores.push(clampedScore);
      this.detector.feedScore(clampedScore);
    }

    return scores;
  }

  /**
   * Feeds a raw confidence score directly (used for deterministic loopback tests).
   */
  public feedScore(score: number): boolean {
    return this.detector.feedScore(score);
  }

  public pause(): void {
    this.detector.pause();
  }

  public resume(): void {
    this.detector.resume();
  }

  /**
   * Halts detection, destroys all `MediaStreamTrack`s, closes `AudioContext`,
   * and releases ONNX `InferenceSession` handles.
   */
  public stop(): void {
    this.detector.stop();
    this.melHistory = [];
    this.embeddingHistory = [];

    if (this.audioCtx) {
      void this.audioCtx.close().catch(() => undefined);
      this.audioCtx = null;
    }

    if (this.sessions) {
      const current = this.sessions;
      this.sessions = null;
      void Promise.resolve(current.mel.release?.()).catch(() => undefined);
      void Promise.resolve(current.embedding.release?.()).catch(() => undefined);
      void Promise.resolve(current.classifier.release?.()).catch(() => undefined);
    }

    if (this.engineStatus !== "models_unavailable") {
      this.setStatus("idle");
    }
  }
}
