import { describe, expect, it } from 'vitest';
import { createPowerSpectrum } from './powerSpectrum.ts';

describe('createPowerSpectrum', () => {
  it('puts all the power of a pure tone in its bin', () => {
    const size = 64;
    const frame = Float32Array.from({ length: size }, (_, index) =>
      Math.sin((2 * Math.PI * 5 * index) / size),
    );
    const power = createPowerSpectrum(frame.length)(frame);

    expect(power).toHaveLength(size / 2);
    power.forEach((value, bin) => {
      expect(value).toBeCloseTo(bin === 5 ? (size / 2) ** 2 : 0, 2);
    });
  });

  it('gives the same result as the definition of the transform', () => {
    const frame = Float32Array.from([0.3, -0.7, 0.1, 0.9, -0.2, 0.4, 0.8, -0.5]);
    createPowerSpectrum(frame.length)(frame).forEach((value, bin) => {
      let real = 0;
      let imaginary = 0;
      frame.forEach((sample, index) => {
        const angle = (-2 * Math.PI * bin * index) / frame.length;
        real += sample * Math.cos(angle);
        imaginary += sample * Math.sin(angle);
      });
      expect(value).toBeCloseTo(real ** 2 + imaginary ** 2, 5);
    });
  });

  it('refuses a length that is not a power of two', () => {
    expect(() => createPowerSpectrum(12)).toThrow(RangeError);
  });
});
