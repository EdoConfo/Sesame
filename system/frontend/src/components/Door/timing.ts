/**
 * Timings shared by the door and the screens around it.
 */
export const timing = {
  /** Shortest press that counts as a recording, in milliseconds. */
  minHoldMs: 400,
  /** Shortest time a voice must be heard in a recording, in milliseconds. */
  minVoiceMs: 200,
  /** Length of the "received" animation, in ms. Always the same, or it would hint at the answer. */
  receivedMs: 1400,
} as const;
