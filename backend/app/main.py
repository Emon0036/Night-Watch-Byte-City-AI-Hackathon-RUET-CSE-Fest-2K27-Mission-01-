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


# Demo dashboard (read-only static files) at "/". Mounted after the API routes, so /health and
# POST /decide are matched first and behave exactly as before; the UI cannot change engine behavior.
STATIC = Path(__file__).resolve().parent.parent / "static"
if (STATIC / "index.html").is_file():
    app.mount("/", StaticFiles(directory=STATIC, html=True), name="ui")
