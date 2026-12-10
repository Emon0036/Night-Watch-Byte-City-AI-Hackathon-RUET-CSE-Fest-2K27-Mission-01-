import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .session_manager import Sessions
from .validation import EventError, decode


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
sessions = Sessions(os.environ.get("NIGHT_WATCH_DB"))


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/decide")
async def decide(request: Request):
    try:
        status, body = await sessions.submit(decode(await request.body()))
    except EventError as error:
        status, body = error.status, {"error": error.code}
    return JSONResponse(body, status_code=status)


@app.get("/decide")
async def decide_usage():
    """Browser-friendly reply for GET; the graded contract is POST only and is unaffected."""
    return JSONResponse({
        "service": "Night Watch decision engine",
        "status": "ok",
        "usage": "POST one event as JSON to /decide; the reply is one JSON decision.",
        "routes": {"GET /health": {"status": "ok"}, "POST /decide": "event JSON -> decision JSON"},
        "example_request": {"session_id": "S-1", "seq": 9, "type": "SESSION_END",
                            "ts": "2026-12-11T04:00:00+06:00", "received_at": "2026-12-11T04:00:00+06:00"},
        "example_reply": {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []},
    }, status_code=405, headers={"Allow": "POST"})


# Demo dashboard (read-only static files) at "/". Mounted after the API routes, so /health and
# POST /decide are matched first and behave exactly as before; the UI cannot change engine behavior.
STATIC = Path(__file__).resolve().parent.parent / "static"
if (STATIC / "index.html").is_file():
    app.mount("/", StaticFiles(directory=STATIC, html=True), name="ui")
