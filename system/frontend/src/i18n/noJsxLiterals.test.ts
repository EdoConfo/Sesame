/**
 * Fails when a component writes user-facing text directly in JSX instead of using the dictionaries.
 *
 * ESLint has no core rule for this and adding a plugin would add a dependency, so the check parses
 * every component with the TypeScript compiler, which the project already uses.
 */
import ts from 'typescript';
import { describe, expect, it } from 'vitest';

/** Attributes whose value is read or heard by the person using the interface. */
const userFacingAttributes = new Set([
  'alt',
  'aria-description',
  'aria-label',
  'aria-placeholder',
  'aria-roledescription',
  'aria-valuetext',
  'label',
  'placeholder',
  'title',
]);

/** Every component source file, test files excluded, keyed by path. */
const sources = import.meta.glob<string>(['../**/*.tsx', '!../**/*.test.tsx'], {
  query: '?raw',
  import: 'default',
  eager: true,
});

function isTextLiteral(node: ts.Node): node is ts.StringLiteral | ts.NoSubstitutionTemplateLiteral {
  return ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node);
}

function hasText(text: string): boolean {
  return text.trim() !== '';
}

/**
 * Lists the hard-coded user-facing strings in a TSX source.
 *
 * @param fileName - Name used in the returned messages.
 * @param source - The file content.
 * @returns One `file:line: text` entry per string found.
 */
function findJsxLiterals(fileName: string, source: string): string[] {
  const file = ts.createSourceFile(
    fileName,
    source,
    ts.ScriptTarget.Latest,
    true,
    ts.ScriptKind.TSX,
  );
  const found: string[] = [];
  const report = (node: ts.Node, text: string) => {
    const { line } = file.getLineAndCharacterOfPosition(node.getStart(file));
    found.push(`${fileName}:${line + 1}: ${JSON.stringify(text.trim())}`);
  };

  const visit = (node: ts.Node) => {
    if (ts.isJsxText(node) && hasText(node.text)) {
      report(node, node.text);
    } else if (
      ts.isJsxExpression(node) &&
      node.expression !== undefined &&
      isTextLiteral(node.expression) &&
      !ts.isJsxAttribute(node.parent) &&
      hasText(node.expression.text)
    ) {
      // Text written as a child expression, e.g. {'Hello'}.
      report(node, node.expression.text);
    } else if (ts.isJsxAttribute(node) && userFacingAttributes.has(node.name.getText(file))) {
      const value = node.initializer;
      const literal = value !== undefined && ts.isJsxExpression(value) ? value.expression : value;
      if (literal !== undefined && isTextLiteral(literal) && hasText(literal.text)) {
        report(node, literal.text);
      }
    }
    ts.forEachChild(node, visit);
  };

  visit(file);
  return found;
}

describe('JSX text', () => {
  it('flags literal text, text expressions and user-facing attributes', () => {
    const source = [
      'export const A = () => <p>Hello</p>;',
      "export const B = () => <p>{'Hello'}</p>;",
      'export const C = () => <img alt="A photo" src="x.png" />;',
      "export const D = () => <input placeholder={'Name'} />;",
    ].join('\n');
    expect(findJsxLiterals('sample.tsx', source)).toHaveLength(4);
  });

  it('allows translated text, whitespace and non user-facing attributes', () => {
    const source = [
      'export const A = () => <p className="note">{t("app.title")}</p>;',
      'export const B = () => <option value="en">{" "}</option>;',
    ].join('\n');
    expect(findJsxLiterals('sample.tsx', source)).toEqual([]);
  });

  it('is never hard-coded in components', () => {
    expect(Object.keys(sources).length).toBeGreaterThan(0);
    const found = Object.entries(sources).flatMap(([path, source]) =>
      findJsxLiterals(path, source),
    );
    expect(found).toEqual([]);
  });
});
