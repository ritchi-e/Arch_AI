"""Redis adapter: minimal RESP client over asyncio (no extra dependency)."""
from __future__ import annotations

import asyncio
import time
from typing import Any

from adapters.base import AdapterError, ExecutionAdapter, Measurement, register_adapter


def _encode(*parts: str | bytes) -> bytes:
    out = [f"*{len(parts)}\r\n".encode()]
    for p in parts:
        b = p if isinstance(p, bytes) else str(p).encode()
        out.append(f"${len(b)}\r\n".encode() + b + b"\r\n")
    return b"".join(out)


async def _read(reader: asyncio.StreamReader) -> Any:
    line = await reader.readline()
    if not line:
        raise AdapterError("connection closed")
    t, rest = line[:1], line[1:-2]
    if t == b"+":
        return rest.decode()
    if t == b"-":
        raise AdapterError(rest.decode())
    if t == b":":
        return int(rest)
    if t == b"$":
        n = int(rest)
        if n < 0:
            return None
        data = await reader.readexactly(n + 2)
        return data[:-2]
    if t == b"*":
        return [await _read(reader) for _ in range(int(rest))]
    raise AdapterError(f"bad RESP type {t!r}")


@register_adapter
class RedisAdapter(ExecutionAdapter):
    kind = "redis"

    async def deploy(self, component: dict[str, Any], config: dict[str, Any]) -> None:
        await super().deploy(component, config)
        self.reader, self.writer = await asyncio.wait_for(
            asyncio.open_connection(self.settings.get("host", "127.0.0.1"), int(self.settings.get("port", 6379))),
            self.timeout_s)
        self.lock = asyncio.Lock()
        if self.settings.get("password"):
            await self._cmd("AUTH", self.settings["password"])

    async def _cmd(self, *parts: str) -> Any:
        async with self.lock:
            self.writer.write(_encode(*parts))
            await self.writer.drain()
            return await asyncio.wait_for(_read(self.reader), self.timeout_s)

    async def execute(self, request: dict[str, Any], context: dict[str, Any]) -> Measurement:
        key = f"{self.settings.get('key_prefix', 'archsim:')}{request.get('key', request.get('id', 0)) % 1000}"
        t0 = time.perf_counter()
        try:
            if request.get("op") == "write":
                await self._cmd("SET", key, "x" * int(self.settings.get("value_bytes", 256)), "EX", "300")
                hit = None
            else:
                hit = (await self._cmd("GET", key)) is not None
            return Measurement(True, time.perf_counter() - t0, extra={"hit": hit})
        except (AdapterError, asyncio.TimeoutError, OSError) as e:
            return Measurement(False, time.perf_counter() - t0, error=str(e))

    async def health_check(self) -> bool:
        try:
            return await self._cmd("PING") == "PONG"
        except Exception:
            return False

    async def shutdown(self) -> None:
        self.writer.close()
