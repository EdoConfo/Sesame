/**
 * Typed client for the backend API.
 *
 * Every request and response type comes from `schema.ts`, which `npm run generate:api` builds
 * from `openapi.json`: no API type is written by hand, so a change in the backend shows up here
 * as a type error.
 */
import createClient, { type Client } from 'openapi-fetch';
import type { paths } from './schema.ts';

export type { components, operations, paths } from './schema.ts';

/** Client whose methods (`GET`, `POST`, ...) accept only the paths and bodies of the schema. */
export type ApiClient = Client<paths>;

/** Address prefix the browser sends API requests to; the dev server forwards it to the backend. */
export const API_BASE_URL = '/api';

/**
 * Create a client for the backend API.
 *
 * @param baseUrl Address prefix put before every path of the schema.
 * @returns A client typed by the OpenAPI schema of the backend.
 */
export function createApiClient(baseUrl: string = API_BASE_URL): ApiClient {
  return createClient<paths>({ baseUrl });
}
