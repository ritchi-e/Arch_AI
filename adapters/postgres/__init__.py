"""PostgreSQL adapter (requires the optional ``psycopg`` dependency)."""
from __future__ import annotations

import time
from typing import Any

from adapters.base import AdapterError, ExecutionAdapter, Measurement, register_adapter


@register_adapter
class PostgresAdapter(ExecutionAdapter):
    kind = "postgres"

    async def deploy(self, component: dict[str, Any], config: dict[str, Any]) -> None:
        await super().deploy(component, config)
        try:
            import psycopg
        except ImportError as e:  # pragma: no cover
            raise AdapterError("install archsim[postgres] to use the PostgreSQL adapter") from e
        self.conn = await psycopg.AsyncConnection.connect(self.settings["dsn"], autocommit=True,
                                                          connect_timeout=int(self.timeout_s))

    async def execute(self, request: dict[str, Any], context: dict[str, Any]) -> Measurement:
        q = self.settings.get("write_query" if request.get("op") == "write" else "read_query", "SELECT 1")
        t0 = time.perf_counter()
        try:
            async with self.conn.cursor() as cur:
                await cur.execute(q)
            return Measurement(True, time.perf_counter() - t0)
        except Exception as e:  # noqa: BLE001 - surfaced as a failed measurement
            return Measurement(False, time.perf_counter() - t0, error=type(e).__name__)

    async def shutdown(self) -> None:
        await self.conn.close()
