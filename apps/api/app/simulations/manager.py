"""Simulation run orchestration: worker dispatch, live progress fan-out and persistence."""
from __future__ import annotations

import asyncio
import multiprocessing as mp
import queue as queue_mod
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from app.config import settings
from app.database.models import (
    Recommendation, SimulationEvent, SimulationMetric, SimulationResult, SimulationRun,
)
from app.database.session import SessionLocal
from app.simulations.worker import worker_main

METRIC_KEYS = None  # persist every windowed series


@dataclass
class Handle:
    run_id: str
    args: tuple
    proc: Any = None
    q: Any = None
    cancel: Any = None
    pause: Any = None
    last: dict = field(default_factory=dict)


class SimulationManager:
    def __init__(self) -> None:
        self.active: dict[str, Handle] = {}
        self.pending: deque[Handle] = deque()
        self.subscribers: dict[str, set[asyncio.Queue]] = {}
        self.loop: asyncio.AbstractEventLoop | None = None
        self.lock = threading.Lock()

    # -- pub/sub ---------------------------------------------------------
    def subscribe(self, run_id: str) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self.subscribers.setdefault(run_id, set()).add(q)
        h = self.active.get(run_id)
        if h and h.last:
            q.put_nowait(h.last)
        return q

    def unsubscribe(self, run_id: str, q: asyncio.Queue) -> None:
        self.subscribers.get(run_id, set()).discard(q)

    def publish(self, run_id: str, msg: dict) -> None:
        subs = list(self.subscribers.get(run_id, ()))
        if not subs or not self.loop:
            return

        def _put():
            for s in subs:
                if s.full():
                    try:
                        s.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                s.put_nowait(msg)
        self.loop.call_soon_threadsafe(_put)

    # -- lifecycle -------------------------------------------------------
    def submit(self, run_id: str, arch_json: dict, cfg_json: dict, opts: dict) -> None:
        h = Handle(run_id, (run_id, arch_json, cfg_json, opts))
        with self.lock:
            if len(self.active) < settings.max_concurrent_runs:
                self._start(h)
            else:
                self.pending.append(h)

    def _start(self, h: Handle) -> None:
        if settings.worker_mode == "thread":
            h.q, h.cancel, h.pause = queue_mod.Queue(), threading.Event(), threading.Event()
            h.proc = threading.Thread(target=worker_main, args=(*h.args, h.q, h.cancel, h.pause), daemon=True)
        else:
            ctx = mp.get_context("spawn")
            h.q, h.cancel, h.pause = ctx.Queue(), ctx.Event(), ctx.Event()
            h.proc = ctx.Process(target=worker_main, args=(*h.args, h.q, h.cancel, h.pause), daemon=True)
        self.active[h.run_id] = h
        self._set(h.run_id, status="running", started_at=datetime.now(timezone.utc))
        h.proc.start()
        self.publish(h.run_id, {"type": "simulation.started", "simulation_id": h.run_id})
        threading.Thread(target=self._pump, args=(h,), daemon=True).start()

    def _finish(self, h: Handle) -> None:
        with self.lock:
            self.active.pop(h.run_id, None)
            if self.pending and len(self.active) < settings.max_concurrent_runs:
                self._start(self.pending.popleft())

    def cancel(self, run_id: str) -> bool:
        h = self.active.get(run_id)
        if h:
            h.cancel.set()
            h.pause.clear()
            return True
        for p in list(self.pending):
            if p.run_id == run_id:
                self.pending.remove(p)
                self._set(run_id, status="cancelled", completed_at=datetime.now(timezone.utc))
                return True
        return False

    def pause(self, run_id: str) -> bool:
        h = self.active.get(run_id)
        if not h:
            return False
        h.pause.set()
        self._set(run_id, status="paused")
        self.publish(run_id, {"type": "simulation.paused", "simulation_id": run_id})
        return True

    def resume(self, run_id: str) -> bool:
        h = self.active.get(run_id)
        if not h:
            return False
        h.pause.clear()
        self._set(run_id, status="running")
        self.publish(run_id, {"type": "simulation.resumed", "simulation_id": run_id})
        return True

    def recover_orphans(self) -> None:
        """Runs left running by a previous API process cannot be resumed; mark them failed."""
        db = SessionLocal()
        try:
            for r in db.query(SimulationRun).filter(SimulationRun.status.in_(["running", "queued", "paused"])):
                r.status = "failed"
                r.error = "worker terminated (API restarted)"
            db.commit()
        finally:
            db.close()

    # -- pump ------------------------------------------------------------
    def _set(self, run_id: str, **fields: Any) -> None:
        db = SessionLocal()
        try:
            r = db.get(SimulationRun, run_id)
            if r:
                for k, v in fields.items():
                    setattr(r, k, v)
                db.commit()
        finally:
            db.close()

    def _pump(self, h: Handle) -> None:
        last_db = 0.0
        try:
            while True:
                try:
                    kind, data = h.q.get(timeout=1.0)
                except queue_mod.Empty:
                    alive = h.proc.is_alive()
                    if not alive:
                        try:
                            kind, data = h.q.get(timeout=2.0)
                        except queue_mod.Empty:
                            raise RuntimeError("simulation worker terminated unexpectedly")
                    else:
                        continue
                if kind == "progress":
                    msg = {"type": "simulation.progress", "simulation_id": h.run_id, **data}
                    h.last = msg
                    self.publish(h.run_id, msg)
                    self.publish(h.run_id, {"type": "component.metrics", "simulation_id": h.run_id, "t": data["t"],
                                            "components": data.get("components", {})})
                    if data.get("requests"):
                        g = data.get("global", {})
                        self.publish(h.run_id, {"type": "request.completed", "simulation_id": h.run_id, "t": data["t"],
                                                **data["requests"], "p50_ms": g.get("p50_ms"),
                                                "p95_ms": g.get("p95_ms"), "p99_ms": g.get("p99_ms")})
                    for ev in data.get("events", []):
                        if ev["type"] in ("component.overloaded", "component.failed", "component.recovered"):
                            self.publish(h.run_id, {"type": ev["type"], "simulation_id": h.run_id, **ev})
                    if time.time() - last_db > 2:
                        self._set(h.run_id, progress=data["progress"])
                        last_db = time.time()
                elif kind == "status":
                    self.publish(h.run_id, {"type": "simulation.status", "simulation_id": h.run_id, **data})
                elif kind == "done":
                    self._persist(h.run_id, data)
                    self.publish(h.run_id, {"type": "simulation.completed", "simulation_id": h.run_id,
                                            "summary": data["summary"]})
                    return
                elif kind == "cancelled":
                    self._set(h.run_id, status="cancelled", completed_at=datetime.now(timezone.utc))
                    self.publish(h.run_id, {"type": "simulation.cancelled", "simulation_id": h.run_id})
                    return
                elif kind == "error":
                    self._set(h.run_id, status="failed", error=data["message"],
                              completed_at=datetime.now(timezone.utc))
                    self.publish(h.run_id, {"type": "simulation.error", "simulation_id": h.run_id, **data})
                    return
        except Exception as e:  # noqa: BLE001
            self._set(h.run_id, status="failed", error=str(e), completed_at=datetime.now(timezone.utc))
            self.publish(h.run_id, {"type": "simulation.error", "simulation_id": h.run_id, "message": str(e)})
        finally:
            if hasattr(h.proc, "join"):
                h.proc.join(timeout=5)
            self._finish(h)

    def _persist(self, run_id: str, result: dict) -> None:
        from engine.analysis.advisor import recommend
        from engine.graph.models import Architecture
        db = SessionLocal()
        try:
            run = db.get(SimulationRun, run_id)
            db.add(SimulationResult(simulation_run_id=run_id, summary_json=result["summary"],
                                    bottlenecks_json=result["bottlenecks"], cost_summary_json=result.get("costs", {}),
                                    full_result_json=result))
            ts = result["timeseries"]
            w = result["run"]["metrics_window_s"]
            rows = []
            for cid, series in ts["components"].items():
                for name, vals in series.items():
                    rows += [{"simulation_run_id": run_id, "component_id": cid, "metric_name": name,
                              "metric_value": float(v), "timestamp": t, "aggregation_window": w}
                             for t, v in zip(ts["t"], vals)]
            for name, vals in ts["global"].items():
                rows += [{"simulation_run_id": run_id, "component_id": "__global__", "metric_name": name,
                          "metric_value": float(v), "timestamp": t, "aggregation_window": w}
                         for t, v in zip(ts["t"], vals)]
            for i in range(0, len(rows), 5000):
                db.bulk_insert_mappings(SimulationMetric, rows[i:i + 5000])
            db.bulk_insert_mappings(SimulationEvent, [
                {"simulation_run_id": run_id, "component_id": e.get("component"), "event_type": e["type"],
                 "event_timestamp": e["t"], "event_payload": e.get("payload", {})} for e in result["events"]])
            try:
                from app.database.models import ArchitectureVersion
                v = db.get(ArchitectureVersion, run.architecture_version_id)
                arch_json = result.get("derived_architecture") or v.graph_json
                for rec in recommend(Architecture(**arch_json), result):
                    db.add(Recommendation(simulation_run_id=run_id, recommendation_type=rec["type"],
                                          explanation=rec["problem"], evidence_json=rec["evidence"],
                                          proposed_changes_json=rec["patch"], details_json=rec,
                                          confidence=rec["confidence"]))
            except Exception:  # noqa: BLE001 - recommendations are best-effort
                pass
            run.status = "completed"
            run.progress = 1.0
            run.completed_at = datetime.now(timezone.utc)
            db.commit()
        finally:
            db.close()


manager = SimulationManager()
