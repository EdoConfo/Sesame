import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

// The backend serves the API on this address in development (see the backend README).
const backendUrl = 'http://127.0.0.1:8000';

export default defineConfig({
  plugins: [react()],
  server: {
    // Proxying keeps the browser on one origin, so the backend needs no CORS rules in development.
    proxy: {
      '/api': {
        target: backendUrl,
        changeOrigin: true,
        // The client prefixes every path with /api, but the backend routes have no prefix.
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.{ts,tsx}'],
  },
});
