import js from '@eslint/js';
import prettier from 'eslint-config-prettier';
import reactHooks from 'eslint-plugin-react-hooks';
import reactRefresh from 'eslint-plugin-react-refresh';
import globals from 'globals';
import tseslint from 'typescript-eslint';

export default tseslint.config(
  { ignores: ['dist', 'coverage'] },
  {
    files: ['**/*.{ts,tsx}'],
    extends: [js.configs.recommended, ...tseslint.configs.strict],
    languageOptions: {
      ecmaVersion: 2022,
      globals: globals.browser,
    },
    plugins: {
      'react-hooks': reactHooks,
      'react-refresh': reactRefresh,
    },
    rules: {
      ...reactHooks.configs.recommended.rules,
      'react-refresh/only-export-components': ['warn', { allowConstantExport: true }],
      '@typescript-eslint/no-explicit-any': 'error',
      // The frontend talks to the backend only through its HTTP API, never through its files.
      'no-restricted-imports': [
        'error',
        {
          patterns: [
            {
              group: ['**/backend', '**/backend/**'],
              message: 'Use the generated API client in src/api/ instead of backend files.',
            },
          ],
        },
      ],
    },
  },
  // Formatting is checked by Prettier, so stylistic lint rules are turned off.
  prettier,
);
