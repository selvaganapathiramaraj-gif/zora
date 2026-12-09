# ZORA screen (frontend)

The React screen for ZORA. See the [main README](../README.md) for what the project does.

Built with React 19, TypeScript, Vite, Tailwind CSS 4 and Vitest. It talks to the FastAPI backend through `/api/drafts`, `/api/stats`, `/api/health` and the sign-in endpoints.

```sh
npm ci           # install
npm run dev      # http://127.0.0.1:5173/app/, sends /api calls to the backend on port 8000
npm test         # tests
npm run lint
npm run build    # writes dist/, which the backend serves at /app/
```

Rules the tests check:
- AI and note text is shown only as plain React text, never as HTML.
- Only `http(s)` links are made clickable.
- Notes stay in memory and are never saved in the browser.

`src/types.ts` mirrors `backend/app/agent/serialize.py`; change both together.
