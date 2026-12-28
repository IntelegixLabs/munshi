"""The FastAPI application.

``get_settings()`` runs at import, so a missing or invalid ``.env`` value stops the
process at startup with the name of the setting (requirement 1.2).

Nothing here runs migrations or seeds. Those are separate commands (requirement 2.8):
``alembic upgrade head`` and ``python -m seeds.seed``.
"""

from __future__ import annotations

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.errors import RecordNotFound
from app.routes import api_router

settings = get_settings()

app = FastAPI(title="Munshi", version="0.1.0")

# Only the origins listed in CORS_ORIGINS may call the API from a browser (requirement
# 26.4). The JWT travels in the Authorization header, so cookies are not allowed.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.exception_handler(RecordNotFound)
async def record_not_found_handler(_request: Request, _exc: RecordNotFound) -> JSONResponse:
    """A missing record and another shop's record give the same ``404`` (requirement 4.7)."""
    return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content={"detail": "Not found"})


app.include_router(api_router)
