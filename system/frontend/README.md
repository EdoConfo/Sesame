# Sesame frontend

React and TypeScript web app built with [Vite](https://vite.dev/). It talks to the backend only
through its HTTP API.

There is one screen, the home, with a vault door to hold while speaking: verification and
enrollment both happen there. The preferences, with the admin panel, and the live analysis open
over it or beside it. How to use them is in [docs/RUNNING.md](../../docs/RUNNING.md).

## Install

From this folder, with Node.js 22 or later:

```bash
npm ci
```

## Run

```bash
npm run dev
```

The dev server forwards every request under `/api` to the backend at `http://127.0.0.1:8000`, so
start the backend first (see `system/backend/README.md`).

## Checks

```bash
npm run lint
npm run typecheck
npm test
npm run build
```

`lint` runs Prettier (formatting) and ESLint, which also forbids importing backend files;
`npm run format` fixes the formatting.

## Folders

| Folder            | Contents                                                              |
| ----------------- | --------------------------------------------------------------------- |
| `src/api/`        | Client generated from the backend OpenAPI schema                      |
| `src/features/`   | Home, enrollment, verification, preferences, admin panel, demo        |
| `src/components/` | Door, microphone and spectrogram functions, small reusable controls   |
| `src/i18n/`       | English and Italian texts                                             |
| `public/`         | Files served as they are, such as the manifest to install the web app |
