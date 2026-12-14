# Deploying the Pile Design Suite on Vercel (web v3.0)

This repository now contains **two frontends over the same untouched v2.7
calculation engine**:

| Path | What it is | Runs where |
|---|---|---|
| `app.py` | Streamlit suite (v2.7, unchanged) | Streamlit Community Cloud |
| `web/` + `api/` | English light-theme web app (v3.0) | **Vercel (free Hobby plan)** |

The Vercel app calls the engine through a single FastAPI serverless function
(`api/index.py`). The engine modules inside `api/` are **byte-exact copies** of
the repo-root modules — never edit them directly; regenerate with:

```bash
python3 scripts/vercel_build/sync_engine.py   # when repo root changes
```

## Deploy steps (dashboard, ~2 minutes)

1. Sign in to <https://vercel.com> using the **GitHub account that owns
   `wael-pile-design`** (Continue with GitHub).
2. Go to <https://vercel.com/new> → import the `wael-pile-design` repository.
   This installs the Vercel GitHub App on the repo → every `git push` to
   `main` auto-deploys (same workflow as the HoldPoint project).
3. Framework preset: leave as **Other** (detected from `vercel.json`).
   Root directory: repository root (default). No environment variables needed.
4. Click **Deploy**. The site is live at `https://<project>.vercel.app`.

The build is intentionally simple: static frontend (`web/`) + one Python
serverless function (`api/index.py`, deps: `fastapi`, `numpy` from
`api/requirements.txt`).

## Local development

```bash
# API (from repo root)
cd api && uvicorn index:app --port 8077
# Static frontend (second terminal)
python -m http.server 8078 --directory web
# open http://127.0.0.1:8078/?api=http://127.0.0.1:8077
```

The `?api=` parameter points the frontend at a non-same-origin API (CORS is
open). In production no parameter is needed — the function and the static
site share the domain.

## API contract

`POST /api/index` with `{"action": "calculate" | "length_study", "payload": {...}}`.
The payload mirrors the on-screen inputs (geometry/loads/reinf/settings/layers).
`GET /` returns a health ping. Validation failures return HTTP 400 with a
`validation.errors` list; engine failures return 500 with the message.

## Golden parity (must always hold)

Verified end-to-end (API tests + browser):

| Case | Qu | FoS |
|---|---|---|
| No toe override (app default) | 3491.88 kN | 1.940 |
| Toe UCS 1590 kPa (Excel methodology) | **3606.39 kN** | **2.004** |
| Length study (req FoS 2.5) | min length **9.58 m**, PASS from 9.7 m | — |

If any deploy changes these numbers, stop and investigate before shipping.

## Troubleshooting

- **API returns 500 `ModuleNotFoundError`** on a fresh deploy: the Python
  runtime did not bundle the sibling engine modules. In `vercel.json`, change
  `"includeFiles": "api/*.py"` to `"includeFiles": "**/*.py"` and redeploy.
- **Cold start ~1-2 s** on the first request after inactivity — normal for
  serverless Python (Hobby plan).
- Calculation limits on Hobby are far above what one design takes (< 1 s of
  CPU), so concurrency effectively scales with Vercel's free function limits.
