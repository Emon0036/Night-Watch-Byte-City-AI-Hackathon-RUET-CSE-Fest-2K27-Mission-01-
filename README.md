# Night Watch — Byte City AI Hackathon (RUET CSE Fest 2K27, Mission 01)

A deterministic banking rule engine. It compiles the desk's English fraud rules into a JSON AST, computes the official facts and historical features, and decides money events through the official ledger pipeline. It processes each session in seq order, handles out-of-order delivery and duplicates, and keeps sessions isolated.

## API contract (the only graded routes)

- `GET /health` → `200 {"status":"ok"}`
- `POST /decide` → one JSON event in, one synchronous JSON response out. The response is the ACK, a money decision, or a `400`/`409`/`422` body of the form `{"error":"CODE"}`.

The React dashboard in `frontend/` is a human-facing demo only. Its production build is committed in `backend/static/` and served read-only at `/` by the same service (mounted after the API routes, so `/health` and `/decide` are unaffected). It shows the API status and can replay a fixture. Rebuild with `cd frontend && npm run build -- --outDir ../backend/static --emptyOutDir`.

Live: https://night-watch-byte-city-ai-hackathon-ruet.onrender.com (dashboard at `/`, API at `/health` and `/decide`).

## Architecture

| File | Role |
|---|---|
| `backend/app/main.py` | FastAPI routes; framework validation errors are not used |
| `backend/app/validation.py` | Strict JSON decoding and event schema → `MALFORMED_JSON`, `MISSING_FIELD`, `INVALID_FIELD`, `UNKNOWN_TYPE` |
| `backend/app/session_manager.py` | Per-session ordered actor: pending buffer, gap timeout from `config.gap_timeout_ms`, shielded futures for duplicates, `PAYLOAD_MISMATCH`/`STALE_SEQ`, optional journal |
| `backend/app/processor.py` | The seven-step pipeline, holds and hourly capacity, freeze, analyst verdicts, internal transfers |
| `backend/app/features.py` | 8 built-in facts and the 49 expanded historical features of the keyword table |
| `backend/app/rules.py`, `keywords.py` | Deterministic English→AST compiler, the 10 operators, evaluation order and stop |
| `backend/app/compiler.py` | Ruleset compilation within the request deadline; optional model fallback (sends rule text only) |
| `backend/app/persistence.py` | Optional SQLite WAL commit journal for restart recovery |

**Provisional policy (not official).** The specification does not say how several matching rules combine. Until the organizers clarify, `rules.aggregate` uses the strongest decision (DECLINE > HOLD > APPROVE) and the unique non-NONE reasons in evaluation order (`["NONE"]` if none remain). `matched_rules` lists every match up to the first matching stop rule.

## Tech stack

| Layer | Technology |
|---|---|
| Language | Python 3.12 |
| API server | FastAPI 0.166, Uvicorn 0.56 (single worker, asyncio) |
| HTTP client (tests, scripts, optional model fallback) | httpx 0.29 |
| Optional persistence | SQLite (WAL journal, Python standard library) |
| Tests | pytest 9.2 (106 tests) |
| Dashboard (demo only) | React 19, TypeScript 5.9, Vite 7 |
| Hosting | Any always-on HTTPS host that runs a Python web service (no Docker required) |

## Setup

Requirements: Python 3.12, Node.js 20+ (only for the dashboard), Git.

```sh
git clone https://github.com/Emon0036/Night-Watch-Byte-City-AI-Hackathon-RUET-CSE-Fest-2K27-Mission-01-.git
cd Night-Watch-Byte-City-AI-Hackathon-RUET-CSE-Fest-2K27-Mission-01-
python -m venv .venv
source .venv/bin/activate          # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r backend/requirements-dev.txt
```

Put the official contest files (Night 0 fixture) in `spec/`; that folder is not committed.

### Run the API

```sh
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1
curl http://127.0.0.1:8000/health    # {"status":"ok"}
```

### Test

```sh
python -m pytest -q backend/tests                                                   # unit + HTTP tests
python scripts/replay_night.py --base-url http://127.0.0.1:8000 --fixture spec/Night_Watch_Night_0.json   # Night 0 replay
python -m scripts.load_test --base-url http://127.0.0.1:8000                        # concurrent burst
```

The replay script accepts several files at once (`--fixture night_a.json night_b.json ...`); a file may hold one night or a JSON list of nights, and each session gets a fresh id so files can be replayed repeatedly. It exits non-zero if any delivery differs from the fixture.

Measured locally (10 Dec 2026): 106 tests pass; Night 0 replay 7/7; burst of 60 debits across 2 sessions with p99 about 0.5 s (limit 8 s).

### Dashboard (optional)

```sh
cd frontend
npm ci
npm run dev        # Vite proxies /health and /decide to port 8000
```

Open the printed URL, click **Import fixture**, choose the Night 0 JSON, then **Run local replay**.

### Deploy

Build command: `pip install -r backend/requirements.txt`
Start command: `uvicorn backend.app.main:app --host 0.0.0.0 --port $PORT --workers 1`

Always run **one worker**, because session state lives in process memory. Set `NIGHT_WATCH_DB` to a file on a persistent disk to journal committed responses and recover after a restart. See `.env.example` for all variables (placeholders only; none are required).

## Notes

- The official contest files belong in `spec/`. That folder is gitignored until redistribution rules are confirmed.
- Night 0 is practice data. Passing it says nothing about hidden-night scores.

## AI agents used

This project was built with AI coding agents working under human direction, following the repository instructions in `AGENTS.md`:

- **OpenAI Codex**: initial project skeleton, backend engine (validation, ordering, ledger pipeline, features, rule compiler), tests, replay/load scripts and the React dashboard.
- **Claude Code** (Anthropic) running the **Claude Opus 5.5** model: specification audit against the Problem Statement and Rule Language, rule-compiler fixes for paraphrased English, and the criteria, timing (§6.2), language (Bangla/Banglish quoted values) and duplicate-request test suites.

The rule engine itself is deterministic code; no AI model is called at decision time unless the optional `NIGHT_WATCH_MODEL_*` fallback is configured (off by default).
