/**
 * Small helpers to call the API one request after the other.
 */

/** A response that carries an error; its body tells which one. */
export class ApiFailure extends Error {
  readonly body: unknown;

  /**
   * @param body - Error body of the response.
   */
  constructor(body: unknown) {
    super('The API answered with an error.');
    this.body = body;
  }
}

/**
 * Waits for a response and returns its data, so that a sequence of requests stops at the first
 * error.
 *
 * @param request - Request sent through the client.
 * @returns The body of the successful response.
 * @throws ApiFailure if the API answered with an error; whatever the client throws if no response
 *   arrived.
 */
export async function must<T>(
  request: Promise<{ readonly data?: T; readonly error?: unknown }>,
): Promise<T> {
  const { data, error } = await request;
  if (data === undefined) {
    throw new ApiFailure(error);
  }
  return data;
}

/**
 * Returns what tells why a request failed: the error body, or the error itself if there is none.
 *
 * @param thrown - Whatever {@link must} threw.
 */
export function failureOf(thrown: unknown): unknown {
  return thrown instanceof ApiFailure ? thrown.body : thrown;
}

/**
 * Waits for some time.
 *
 * @param milliseconds - Time to wait, in milliseconds.
 */
export function wait(milliseconds: number): Promise<void> {
  return new Promise((resolve) => {
    setTimeout(resolve, milliseconds);
  });
}
