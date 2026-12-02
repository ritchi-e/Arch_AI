"""ArchSim AI API (modular monolith). Simulations run in independent worker processes."""
from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from sqlalchemy import func
from sqlalchemy.orm import Session
from fastapi.staticfiles import StaticFiles

from app.architectures.router import router as architectures_router
from app.assistant.router import router as assistant_router
from app.auth.router import router as auth_router
from app.challenges.router import router as challenges_router
from app.components.router import router as components_router
from app.config import settings
from app.database.session import SessionLocal, get_db, init_db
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

# -- Prometheus metrics (platform health only; no project data) ---------------
_http: dict[tuple[str, str, str], list[float]] = {}


@app.middleware("http")
async def _count_requests(request, call_next):
    t0 = time.perf_counter()
    response = await call_next(request)
    route = request.scope.get("route")
    path = getattr(route, "path", "unmatched")
    if path.startswith("/api/"):
        key = (request.method, path, f"{response.status_code // 100}xx")
        c = _http.setdefault(key, [0, 0.0])
        c[0] += 1
        c[1] += time.perf_counter() - t0
    return response


@app.get("/metrics", include_in_schema=False, response_class=PlainTextResponse)
def prometheus_metrics(db: Session = Depends(get_db)):
    from app.database.models import SimulationRun
    from app.simulations.manager import manager
    lines = ["# HELP archsim_simulation_runs Simulation runs by status.", "# TYPE archsim_simulation_runs gauge"]
    for status, n in db.query(SimulationRun.status, func.count()).group_by(SimulationRun.status):
        lines.append(f'archsim_simulation_runs{{status="{status}"}} {n}')
    lines += ["# HELP archsim_workers_active Simulation workers currently running.",
              "# TYPE archsim_workers_active gauge", f"archsim_workers_active {len(manager.active)}",
              "# HELP archsim_workers_queued Runs waiting for a free worker.",
              "# TYPE archsim_workers_queued gauge", f"archsim_workers_queued {len(manager.pending)}",
              "# HELP archsim_workers_capacity Maximum concurrent simulation workers.",
              "# TYPE archsim_workers_capacity gauge", f"archsim_workers_capacity {settings.max_concurrent_runs}",
              "# HELP archsim_websocket_subscribers Live WebSocket subscribers.",
              "# TYPE archsim_websocket_subscribers gauge",
              f"archsim_websocket_subscribers {sum(len(v) for v in manager.subscribers.values())}",
              "# HELP archsim_http_requests_total API requests.", "# TYPE archsim_http_requests_total counter"]
    for (m, path, cls), (n, _) in sorted(_http.items()):
        lines.append(f'archsim_http_requests_total{{method="{m}",route="{path}",code="{cls}"}} {n}')
    lines += ["# HELP archsim_http_request_seconds_sum Time spent serving API requests.",
              "# TYPE archsim_http_request_seconds_sum counter"]
    for (m, path, cls), (_, secs) in sorted(_http.items()):
        lines.append(f'archsim_http_request_seconds_sum{{method="{m}",route="{path}",code="{cls}"}} {secs:.6f}')
    return "\n".join(lines) + "\n"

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
