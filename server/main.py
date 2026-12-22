"""Servidor FastAPI do Cortex.

Expõe o nucleo cognitivo via HTTP. Usado pelo CLI, pela UI web
e por qualquer outro cliente futuro.

Startup: init_state() cria Memory, Registry, Router, Loop.
Shutdown: shutdown_state() fecha as conexoes.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

from server.deps import get_state, init_state, shutdown_state
from server.routes import (
    audit,
    calendar,
    chat,
    health,
    memory,
    notes,
    personal,
    persistent_alarms,
    projects,
    providers,
    sessions,
    sources,
    studio,
    sync,
    voice,
)
from cortex.utils.logging import get_logger

log = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("server_starting")
    state = init_state()

    # inicia o scheduler em background
    from cortex.scheduler.service import start_scheduler, stop_scheduler
    await start_scheduler(state.memory, check_interval=30.0, sound_enabled=True)

    from cortex.integrations.telegram import start_telegram, stop_telegram
    await start_telegram(state.memory, state.loop)

    yield

    log.info("server_shutting_down")
    await stop_telegram()
    await stop_scheduler()
    shutdown_state()


app = FastAPI(
    title="Cortex",
    description="Assistente pessoal hibrido, governado e offline-first.",
    version="0.2.0",
    lifespan=lifespan,
)

# CORS para o frontend em dev (Vite roda em 5173)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# rotas: na raiz (CLI, mobile) e sob /api (UI web servida pelo proprio servidor)
_ROUTERS = (
    health, chat, projects, sessions, sources, providers, calendar, notes,
    memory, audit, voice, sync, persistent_alarms, personal, studio,
)
for _module in _ROUTERS:
    app.include_router(_module.router)
    app.include_router(_module.router, prefix="/api", include_in_schema=False)


_WEB_DIST = Path(__file__).resolve().parent.parent / "web" / "dist"

if (_WEB_DIST / "index.html").is_file():
    app.mount("/assets", StaticFiles(directory=_WEB_DIST / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    async def root():
        return FileResponse(_WEB_DIST / "index.html")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa_fallback(path: str):
        candidate = (_WEB_DIST / path).resolve()
        if candidate.is_file() and candidate.is_relative_to(_WEB_DIST):
            return FileResponse(candidate)
        if path.startswith("api/"):
            raise HTTPException(status_code=404)
        return FileResponse(_WEB_DIST / "index.html")
else:
    @app.get("/")
    async def root():
        return {
            "name": "Cortex",
            "version": "0.2.0",
            "docs": "/docs",
            "health": "/health",
            "web": "rode 'npm run build' em web/ para servir a interface aqui",
        }
