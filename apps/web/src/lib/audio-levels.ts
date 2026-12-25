/**
 * Web Audio RMS & AnalyserNode Level Utilities (Phase 9 Task 4).
 * Pure client-safe math with zero external dependencies.
 */

export interface AnalyserLike {
  readonly fftSize: number;
  getFloatTimeDomainData?: (array: Float32Array<ArrayBuffer>) => void;
  getByteTimeDomainData?: (array: Uint8Array<ArrayBuffer>) => void;
}

/**
 * Computes the Root Mean Square (RMS) amplitude of a PCM Float32Array buffer,
 * clamped strictly to [0, 1]. Silence (all zeros or empty buffer) returns 0.
 */
export function rms(buf: Float32Array): number {
  if (!buf || buf.length === 0) {
    return 0;
  }

  let sumSquares = 0;
  for (let i = 0; i < buf.length; i++) {
    const sample = buf[i];
    if (Number.isFinite(sample)) {
      sumSquares += sample * sample;
    }
  }

  if (sumSquares <= 0) {
    return 0;
  }

  const value = Math.sqrt(sumSquares / buf.length);
  return Math.max(0, Math.min(1, value));
}

/**
 * Reads time-domain samples from a Web Audio `AnalyserNode` and returns a normalized
 * sound reactivity level in [0, 1].
 */
export function levelFromAnalyser(
  analyser: AnalyserLike | null | undefined,
  gain = 3.0,
  noiseFloor = 0.005
): number {
  if (!analyser || !Number.isFinite(analyser.fftSize) || analyser.fftSize <= 0) {
    return 0;
  }

  const size = Math.min(Math.max(32, Math.trunc(analyser.fftSize)), 4096);
  let rawRms = 0;

  if (typeof analyser.getFloatTimeDomainData === "function") {
    const floatBuf = new Float32Array(new ArrayBuffer(size * 4));
    analyser.getFloatTimeDomainData(floatBuf);
    rawRms = rms(floatBuf);
  } else if (typeof analyser.getByteTimeDomainData === "function") {
    const byteBuf = new Uint8Array(new ArrayBuffer(size));
    analyser.getByteTimeDomainData(byteBuf);
    const floatBuf = new Float32Array(size);
    for (let i = 0; i < size; i++) {
      floatBuf[i] = (byteBuf[i] - 128) / 128;
    }
    rawRms = rms(floatBuf);
  } else {
    return 0;
  }

  if (rawRms <= noiseFloor) {
    return 0;
  }

  const scaled = (rawRms - noiseFloor) * gain;
  return Math.max(0, Math.min(1, scaled));
}
