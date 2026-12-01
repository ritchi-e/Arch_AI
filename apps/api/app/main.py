"""ArchSim AI API (modular monolith). Simulations run in independent worker processes."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.architectures.router import router as architectures_router
from app.assistant.router import router as assistant_router
from app.auth.router import router as auth_router
from app.challenges.router import router as challenges_router
from app.components.router import router as components_router
from app.config import settings
from app.database.session import SessionLocal, init_db
from app.economics.router import router as economics_router
from app.economics.router import seed_pricing
from app.projects.router import router as projects_router
from app.simulations.manager import manager
from app.simulations.router import router as simulations_router
from app.workloads.router import router as workloads_router
from engine import ENGINE_VERSION


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    db = SessionLocal()
    try:
        seed_pricing(db)
    finally:
        db.close()
    manager.loop = asyncio.get_running_loop()
    manager.recover_orphans()
    yield


app = FastAPI(title="ArchSim AI", version=ENGINE_VERSION, lifespan=lifespan,
              description="AI-native system design and infrastructure simulator")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])

api = APIRouter(prefix="/api/v1")
for r in (auth_router, projects_router, architectures_router, components_router, workloads_router,
          simulations_router, economics_router, assistant_router, challenges_router):
    api.include_router(r)


@api.get("/health")
def health():
    from app.assistant.service import _anthropic_available
    return {"status": "ok", "engine_version": ENGINE_VERSION, "worker_mode": settings.worker_mode,
            "assistant": "llm" if _anthropic_available() else "offline-analyst",
            "real_execution": settings.allow_real_execution}


app.include_router(api)
# WebSocket also reachable without the /api/v1 prefix, as in the spec: /ws/simulations/{id}
app.add_api_websocket_route("/ws/simulations/{simulation_id}",
                            next(r.endpoint for r in simulations_router.routes if getattr(r, "path", "").startswith("/ws")))

if settings.web_dist.exists():
    app.mount("/assets", StaticFiles(directory=settings.web_dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = settings.web_dist / path
        if path and f.is_file():
            return FileResponse(f)
        return FileResponse(settings.web_dist / "index.html")
