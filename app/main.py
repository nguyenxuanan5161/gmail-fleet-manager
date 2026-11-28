"""FastAPI entrypoint for Gmail Fleet Manager."""

from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.database.connection import init_db
from app.routers import accounts, analytics, audit, gmail, workspace

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description=(
        "Centralized management platform for 100–500+ personal Gmail and Google Workspace "
        "accounts using official OAuth 2.0 Gmail API and Google Admin SDK Directory API."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(accounts.router)
app.include_router(gmail.router)
app.include_router(workspace.router)
app.include_router(analytics.router)
app.include_router(audit.router)


@app.get("/health", tags=["System"])
def health_check():
    """Lightweight liveness probe."""
    return {"status": "ok", "service": settings.app_name, "env": settings.app_env}
