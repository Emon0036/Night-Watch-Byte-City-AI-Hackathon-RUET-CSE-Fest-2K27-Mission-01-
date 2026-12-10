import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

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
