// @vitest-environment node
// Generating the client needs no DOM, and the generator expects the Node.js globals.
import openapiTS, { astToString, COMMENT_HEADER } from 'openapi-typescript';
import { format, type Options } from 'prettier';
import { describe, expect, it } from 'vitest';
import prettierConfig from '../../.prettierrc.json?raw';
import openapiSource from '../../openapi.json?raw';
import schemaSource from './schema.ts?raw';

/**
 * Generate the client types from `openapi.json` exactly as `npm run generate:api` does.
 *
 * @returns The formatted source `schema.ts` should contain.
 */
async function generateSchema(): Promise<string> {
  const ast = await openapiTS(JSON.parse(openapiSource) as Parameters<typeof openapiTS>[0]);
  const options = JSON.parse(prettierConfig) as Options;
  return format(`${COMMENT_HEADER}${astToString(ast)}`, { ...options, parser: 'typescript' });
}

describe('generated API client', () => {
  it('is up to date with openapi.json', async () => {
    // A failure means the schema changed without the client: run `npm run generate:api`.
    expect(schemaSource).toBe(await generateSchema());
  });
});
