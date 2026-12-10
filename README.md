# Night Watch — Byte City AI Hackathon (RUET CSE Fest 2K27, Mission 01)

A deterministic banking rule engine. It compiles the desk's English fraud rules into a JSON AST, computes the official facts and historical features, and decides money events through the official ledger pipeline. It processes each session in seq order, handles out-of-order delivery and duplicates, and keeps sessions isolated.

## API contract (the only graded routes)

- `GET /health` → `200 {"status":"ok"}`
- `POST /decide` → one JSON event in, one synchronous JSON response out. The response is the ACK, a money decision, or a `400`/`409`/`422` body of the form `{"error":"CODE"}`.

The React dashboard in `frontend/` is a human-facing demo only. The API does not serve it and does not depend on it.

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

## Run and test (Python 3.12, Node 20+)

```sh
pip install -r backend/requirements-dev.txt
python -m pytest -q backend/tests
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1
python scripts/replay_night.py --base-url http://127.0.0.1:8000 --fixture spec/Night_Watch_Night_0.json
python -m scripts.load_test --base-url http://127.0.0.1:8000
```

Dashboard: `cd frontend && npm ci && npm run dev` (Vite proxies `/health` and `/decide` to port 8000); `npm run build` for static assets.

Production start (one worker): `uvicorn backend.app.main:app --host 0.0.0.0 --port $PORT --workers 1`.

Always run **one worker**, because session state lives in process memory. Set `NIGHT_WATCH_DB` to a file on a persistent disk to journal committed responses and recover after a restart. See `.env.example` for all variables (placeholders only).

## Notes

- The official contest files belong in `spec/`. That folder is gitignored until redistribution rules are confirmed.
- Night 0 is practice data. Passing it says nothing about hidden-night scores.

## AI agents used

This project was built with AI coding agents working under human direction, following the repository instructions in `AGENTS.md`:

- **OpenAI Codex**: initial project skeleton, backend engine (validation, ordering, ledger pipeline, features, rule compiler), tests, replay/load scripts and the React dashboard.
- **Claude Code (Anthropic, Claude Opus 5.5)**: specification audit against the Problem Statement and Rule Language, rule-compiler fixes for paraphrased English, and the criteria, timing (§6.2), language (Bangla/Banglish quoted values) and duplicate-request test suites.

The rule engine itself is deterministic code; no AI model is called at decision time unless the optional `NIGHT_WATCH_MODEL_*` fallback is configured (off by default).
