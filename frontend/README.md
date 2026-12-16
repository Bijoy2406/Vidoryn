# ClipHarbor frontend

Use Node.js 22+ and run `npm ci`, then `npm run dev`. Start FastAPI separately as described in the [repository setup](../README.md). The active interface lives in `app/`, `components/` and `lib/`.

Development uses `http://localhost:8000` for the API. Set `NEXT_PUBLIC_BACKEND_URL` in `.env.local` to override it. A production build defaults to same-origin HTTPS and WSS when served over TLS.

Use `npm run build` with `npm start` for standalone Next.js hosting or `FLUX_EXPORT=1 npm run build` to produce `out/` for the FastAPI container. See the [test instructions](../README.md#verification) for the browser smoke test.
