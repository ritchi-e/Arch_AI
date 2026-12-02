"""Kafka adapter: measures produce latency, or produce→consume round-trip latency, on a real cluster.

Settings: ``bootstrap_servers``, ``topic``, ``message_bytes``, ``mode`` (``produce`` | ``roundtrip``),
``acks`` and optional SASL (``sasl_mechanism``, ``sasl_username_env``, ``sasl_password_env``).
Requires the optional ``aiokafka`` package. ArchSim only writes to the topic you name;
use a dedicated test topic.
"""
from __future__ import annotations

import asyncio
import os
import time
from typing import Any

from adapters.base import AdapterError, ExecutionAdapter, Measurement, register_adapter


@register_adapter
class KafkaAdapter(ExecutionAdapter):
    kind = "kafka"

    async def deploy(self, component: dict[str, Any], config: dict[str, Any]) -> None:
        await super().deploy(component, config)
        try:
            from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
        except ImportError as e:
            raise AdapterError("the Kafka adapter needs the optional 'aiokafka' package (pip install aiokafka)") from e
        s = self.settings
        if not s.get("topic") or s["topic"].startswith("__"):
            raise AdapterError("set a dedicated test topic (internal topics are refused)")
        common: dict[str, Any] = {"bootstrap_servers": s["bootstrap_servers"]}
        if s.get("sasl_mechanism"):
            common.update(security_protocol="SASL_SSL", sasl_mechanism=s["sasl_mechanism"],
                          sasl_plain_username=s.get("sasl_username"), sasl_plain_password=s.get("sasl_password"))
        self.payload = os.urandom(int(s.get("message_bytes", 1024)))
        self.producer = AIOKafkaProducer(acks=s.get("acks", "all"), request_timeout_ms=int(self.timeout_s * 1000),
                                         **common)
        await self.producer.start()
        self.consumer = None
        self.waiters: dict[bytes, asyncio.Future] = {}
        if s.get("mode", "produce") == "roundtrip":
            self.consumer = AIOKafkaConsumer(s["topic"], auto_offset_reset="latest",
                                             group_id=f"archsim-{self.component_id}", **common)
            await self.consumer.start()
            self._reader = asyncio.create_task(self._read())

    async def _read(self) -> None:
        async for msg in self.consumer:
            fut = self.waiters.pop(msg.key or b"", None)
            if fut and not fut.done():
                fut.set_result(time.perf_counter())

    async def execute(self, request: dict[str, Any], context: dict[str, Any]) -> Measurement:
        key = os.urandom(8)
        t0 = time.perf_counter()
        try:
            if self.consumer is not None:
                fut = asyncio.get_running_loop().create_future()
                self.waiters[key] = fut
                await self.producer.send_and_wait(self.settings["topic"], self.payload, key=key)
                produced = time.perf_counter() - t0
                done = await asyncio.wait_for(fut, timeout=self.timeout_s)
                return Measurement(True, done - t0, extra={"produce_s": produced, "mode": "roundtrip"})
            await self.producer.send_and_wait(self.settings["topic"], self.payload, key=key)
            return Measurement(True, time.perf_counter() - t0, extra={"mode": "produce"})
        except asyncio.TimeoutError:
            self.waiters.pop(key, None)
            return Measurement(False, time.perf_counter() - t0, error="timeout")
        except Exception as e:  # aiokafka errors
            return Measurement(False, time.perf_counter() - t0, error=type(e).__name__)

    async def health_check(self) -> bool:
        try:
            await self.producer.client.force_metadata_update()
            return True
        except Exception:
            return False

    async def shutdown(self) -> None:
        if self.consumer is not None:
            self._reader.cancel()
            await self.consumer.stop()
        await self.producer.stop()
