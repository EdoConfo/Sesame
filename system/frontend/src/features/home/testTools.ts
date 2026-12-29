/**
 * A fake backend and a clock moved by hand, shared by the tests of the home.
 */
import { act } from '@testing-library/react';
import { vi } from 'vitest';
import { wait } from './api.ts';

/** Address of the fake backend: Node.js refuses relative addresses outside a page. */
export const backendUrl = 'http://127.0.0.1:8000/api';

/** A request received by the fake backend. */
export interface SentRequest {
  readonly method: string;
  readonly path: string;
  readonly body: unknown;
}

/** Status and JSON body the fake backend answers with. */
export type Reply = readonly [number, unknown];

/**
 * Reads a request body: JSON as an object, a multipart form as the names of its fields.
 *
 * The body is read as text because the Blob of jsdom reaches the Node.js `Request` without its
 * bytes, which makes `Request.formData()` fail; a browser sends the real clip.
 */
async function readBody(request: Request): Promise<unknown> {
  const text = await request.text();
  if ((request.headers.get('content-type') ?? '').startsWith('multipart/form-data')) {
    return [...text.matchAll(/\bname="(\w+)"/g)].map((match) => match[1]);
  }
  return text === '' ? null : JSON.parse(text);
}

/**
 * Replaces `fetch` with a fake backend.
 *
 * @param defaultReply - Gives the reply for a `METHOD /path` key.
 * @param overrides - Replies for some keys, each used once before the default reply.
 * @param delayMs - Time the backend takes to answer, in milliseconds.
 * @returns Every request received, in order.
 */
export function stubFetch(
  defaultReply: (key: string) => Reply,
  overrides: Readonly<Record<string, Reply[]>> = {},
  delayMs = 0,
): SentRequest[] {
  const sent: SentRequest[] = [];
  const queued = new Map(Object.entries(overrides).map(([key, replies]) => [key, [...replies]]));
  vi.stubGlobal(
    'fetch',
    vi.fn<typeof fetch>(async (input) => {
      const request = input as Request;
      const path = new URL(request.url).pathname.replace(/^\/api/, '');
      sent.push({ method: request.method, path, body: await readBody(request) });
      const key = `${request.method} ${path}`;
      await wait(delayMs);
      const [status, body] = queued.get(key)?.shift() ?? defaultReply(key);
      return Response.json(body, { status });
    }),
  );
  return sent;
}

// Taken before the clock is replaced: the bodies of the requests are read in real time.
const realSetImmediate = setImmediate;

/** Longest time that passes without showing the changes, in milliseconds. */
const stepMs = 100;

/** Lets some time pass, with the requests and the animations that end in it. */
export async function pass(milliseconds: number): Promise<void> {
  let left = milliseconds;
  do {
    const step = Math.min(left, stepMs);
    left -= step;
    // One step at a time, because the screen changes only when `act` ends.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(step);
      await new Promise((resolve) => {
        realSetImmediate(resolve);
      });
    });
  } while (left > 0);
}
