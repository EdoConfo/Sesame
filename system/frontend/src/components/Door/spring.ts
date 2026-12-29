/**
 * Damped spring, which gives the parts of the door a natural movement.
 */

/** Longest step of the simulation, in seconds: longer ones make stiff springs unstable. */
const maxStep = 0.012;

/** A value pulled towards a target; the target can change at any moment without a jump. */
export class Spring {
  /** Value of this moment. */
  value: number;
  /** Value the spring goes to. */
  target: number;
  /** Speed of the value, in units per second. */
  velocity = 0;

  /**
   * Creates a spring at rest.
   *
   * @param value - Starting value and target.
   * @param stiffness - Strength of the pull towards the target.
   * @param damping - Resistance to the movement; a low one lets the value swing past the target.
   */
  constructor(
    value: number,
    private readonly stiffness: number,
    private readonly damping: number,
  ) {
    this.value = value;
    this.target = value;
  }

  /** Moves the value on by some seconds, in steps short enough when frames are slow. */
  advance(seconds: number): void {
    for (let left = seconds; left > 0; left -= maxStep) {
      const dt = Math.min(maxStep, left);
      const pull = -this.stiffness * (this.value - this.target) - this.damping * this.velocity;
      this.velocity += pull * dt;
      this.value += this.velocity * dt;
    }
  }

  /** Puts the value at rest on a new target, without any movement. */
  set(value: number): void {
    this.value = value;
    this.target = value;
    this.velocity = 0;
  }
}
