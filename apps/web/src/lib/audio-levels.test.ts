import { describe, expect, it } from "vitest";
import { levelFromAnalyser, rms, type AnalyserLike } from "./audio-levels";

describe("audio-levels (Phase 9 Task 4)", () => {
  it("rms of silence is 0", () => {
    expect(rms(new Float32Array(128))).toBe(0);
    expect(rms(new Float32Array(0))).toBe(0);
  });

  it("computes accurate RMS for constant and sinusoidal signals and clamps to [0, 1]", () => {
    const half = new Float32Array(64).fill(0.5);
    expect(rms(half)).toBeCloseTo(0.5, 5);

    const sine = new Float32Array(1000);
    for (let i = 0; i < sine.length; i++) {
      sine[i] = 0.4 * Math.sin((2 * Math.PI * i) / 50);
    }
    expect(rms(sine)).toBeCloseTo(0.4 / Math.SQRT2, 2);

    const loud = new Float32Array([2.5, -2.5, Number.NaN]);
    expect(rms(loud)).toBe(1);
  });

  it("extracts normalized [0, 1] level from float and byte AnalyserNode fakes", () => {
    expect(levelFromAnalyser(null)).toBe(0);

    const silentFloatAnalyser: AnalyserLike = {
      fftSize: 256,
      getFloatTimeDomainData(arr) {
        arr.fill(0);
      },
    };
    expect(levelFromAnalyser(silentFloatAnalyser)).toBe(0);

    const activeFloatAnalyser: AnalyserLike = {
      fftSize: 256,
      getFloatTimeDomainData(arr) {
        arr.fill(0.2);
      },
    };
    const floatLevel = levelFromAnalyser(activeFloatAnalyser);
    expect(floatLevel).toBeGreaterThan(0.5);
    expect(floatLevel).toBeLessThanOrEqual(1);

    const byteAnalyser: AnalyserLike = {
      fftSize: 128,
      getByteTimeDomainData(arr) {
        arr.fill(160); // (160 - 128) / 128 = 0.25
      },
    };
    const byteLevel = levelFromAnalyser(byteAnalyser);
    expect(byteLevel).toBeGreaterThan(0.6);
    expect(byteLevel).toBeLessThanOrEqual(1);
  });
});
