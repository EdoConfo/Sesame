/**
 * Fast Fourier transform of a frame of audio.
 */

/**
 * Prepares the transform for frames of a given size.
 *
 * Iterative radix-2 algorithm (Cooley and Tukey, 1965). The sines and cosines are computed only
 * once, because they would take longer than the transform itself.
 *
 * @param size - Samples in each frame; it must be a power of two.
 * @returns A function that takes a frame, already windowed, and gives the power of the first half
 *   of the bins, from 0 Hz up to the Nyquist frequency excluded. The other half would be its
 *   mirror image.
 * @throws RangeError if the size is not a power of two.
 */
export function createPowerSpectrum(size: number): (frame: Float32Array) => Float32Array {
  if (size < 2 || (size & (size - 1)) !== 0) {
    throw new RangeError('The frame length must be a power of two.');
  }
  const angles = Array.from({ length: size / 2 }, (_, index) => (-2 * Math.PI * index) / size);
  const cosines = Float64Array.from(angles, Math.cos);
  const sines = Float64Array.from(angles, Math.sin);

  return (frame) => {
    const real = new Float64Array(size);
    const imaginary = new Float64Array(size);

    // The algorithm takes the samples in the order given by their index with its bits reversed.
    let reversed = 0;
    for (let index = 0; index < size; index += 1) {
      real[reversed] = frame[index] ?? 0;
      let bit = size >> 1;
      while (bit > 0 && (reversed & bit) !== 0) {
        reversed ^= bit;
        bit >>= 1;
      }
      reversed |= bit;
    }

    for (let half = 1; half < size; half *= 2) {
      for (let step = 0; step < half; step += 1) {
        const turn = step * (size / 2 / half);
        const cosine = cosines[turn] ?? 0;
        const sine = sines[turn] ?? 0;
        for (let even = step; even < size; even += 2 * half) {
          const odd = even + half;
          const evenReal = real[even] ?? 0;
          const evenImaginary = imaginary[even] ?? 0;
          const oddReal = real[odd] ?? 0;
          const oddImaginary = imaginary[odd] ?? 0;
          const turnedReal = oddReal * cosine - oddImaginary * sine;
          const turnedImaginary = oddReal * sine + oddImaginary * cosine;
          real[even] = evenReal + turnedReal;
          imaginary[even] = evenImaginary + turnedImaginary;
          real[odd] = evenReal - turnedReal;
          imaginary[odd] = evenImaginary - turnedImaginary;
        }
      }
    }

    const power = new Float32Array(size / 2);
    for (let bin = 0; bin < power.length; bin += 1) {
      power[bin] = (real[bin] ?? 0) ** 2 + (imaginary[bin] ?? 0) ** 2;
    }
    return power;
  };
}
