# Pile Design Suite Pro — خوازيق

Interactive geotechnical + structural design tool for **bored piles**
(borehole breaker: bearing, settlement, lateral analysis, structural checks,
length study, printable report). Production version **v3.3.0** (Phase 1,
items 1-a..1-w, approved).

Developed by **Eng. Wael Radwan**.

## Architecture (single source of truth)

| Path | What it is | Runs where |
|---|---|---|
| `web/` | English light-theme static frontend | Vercel (static) |
| `api/` | FastAPI serverless function + calculation engine | Vercel (Python) |
| `docs/` | Deployment guide and documentation | — |

The calculation engine lives **only inside `api/`** (`inputs.py`,
`geotechnical_pro.py`, `structural.py`, `reese_matlock.py`, `utils.py`,
`report.py`, entry point `index.py`). There are no duplicate engine copies
anywhere else in the repository.

> The pre-v3.0 Streamlit suite (`app.py` + root engine copies, v2.5-era) was
> removed from the working tree in the legacy cleanup commit. It remains
> retrievable forever from git history, e.g.
> `git show v3.2.5-stable-baseline:app.py`.

## Local development

```bash
# API (from repo root)
cd api && uvicorn index:app --port 8077
# Static frontend (second terminal)
python -m http.server 8078 --directory web
# open http://127.0.0.1:8078/?api=http://127.0.0.1:8077
```

API contract: `POST /api/index` with
`{"action": "calculate" | "length_study", "payload": {...}}`. See
`docs/DEPLOY_VERCEL.md` for deployment and parity-gate details.

## Disclaimer

This tool is for preliminary design assistance by qualified engineers.
Always verify results against the applicable codes and project specifications.
