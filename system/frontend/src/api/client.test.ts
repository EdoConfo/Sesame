import { afterEach, describe, expect, it, vi } from 'vitest';
import { createApiClient } from './client.ts';

// Node.js refuses relative addresses outside a page, so the tests give the client a full one.
const backendUrl = 'http://127.0.0.1:8000/api';

afterEach(() => {
  vi.unstubAllGlobals();
});

/**
 * Replace `fetch` with a stub answering every request with the given JSON body.
 *
 * @param body The JSON body of the response.
 * @returns The stub, to inspect the requests it received.
 */
function stubFetch(body: unknown) {
  const fetchStub = vi.fn<typeof fetch>(async () =>
    Response.json(body, { status: 200, headers: { 'Content-Type': 'application/json' } }),
  );
  vi.stubGlobal('fetch', fetchStub);
  return fetchStub;
}

describe('createApiClient', () => {
  it('sends requests to the schema path under the base address', async () => {
    const fetchStub = stubFetch({ profile: 'fake', status: 'ok', version: '0.1.0' });

    await createApiClient(backendUrl).GET('/health');

    const request = fetchStub.mock.calls[0]?.[0];
    expect(request).toBeInstanceOf(Request);
    expect((request as Request).url).toBe(`${backendUrl}/health`);
  });

  it('returns the response body typed by the schema', async () => {
    stubFetch({ profile: 'fake', status: 'ok', version: '0.1.0' });

    const { data, error } = await createApiClient(backendUrl).GET('/health');

    expect(error).toBeUndefined();
    expect(data?.profile).toBe('fake');
  });
});
