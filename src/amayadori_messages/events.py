"""In-process pub/sub event broker backing Server-Sent Events (/api/v1/events/stream)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from typing import Any


_SHUTDOWN = object()


class EventBroker:
    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[Any]] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._closed = False

    def publish(self, event_type: str, data: dict[str, Any]) -> None:
        if self._closed:
            return
        envelope = {
            "event": event_type,
            "data": {
                **data,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            },
        }
        stale: list[asyncio.Queue[Any]] = []
        for queue in list(self._subscribers):
            try:
                queue.put_nowait(envelope)
            except asyncio.QueueFull:
                stale.append(queue)
        for q in stale:
            self._subscribers.discard(q)

    def _signal_shutdown(self) -> None:
        for queue in list(self._subscribers):
            try:
                queue.put_nowait(_SHUTDOWN)
            except asyncio.QueueFull:
                try:
                    queue.get_nowait()
                    queue.put_nowait(_SHUTDOWN)
                except Exception:
                    pass

    def close_all(self) -> None:
        """Signal all active SSE streams to exit immediately during server shutdown."""
        self._closed = True
        loop = self._loop
        if loop is not None and loop.is_running():
            try:
                loop.call_soon_threadsafe(self._signal_shutdown)
                return
            except RuntimeError:
                pass
        self._signal_shutdown()

    async def subscribe(self) -> AsyncIterator[str]:
        if self._closed:
            return
        self._loop = asyncio.get_running_loop()
        queue: asyncio.Queue[Any] = asyncio.Queue(maxsize=256)
        self._subscribers.add(queue)
        try:
            yield ": connected\n\n"
            while not self._closed:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=20.0)
                    if item is _SHUTDOWN:
                        return
                    yield f"event: {item['event']}\ndata: {json.dumps(item['data'], ensure_ascii=False)}\n\n"
                except TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            self._subscribers.discard(queue)
