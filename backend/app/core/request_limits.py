"""Small local-demo request guards for uploads and authentication abuse."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable
from typing import Any

from starlette.responses import JSONResponse


UPLOAD_LIMITS = {
    "/api/analysis/upload": 20 * 1024 * 1024,
    "/api/video/upload": 200 * 1024 * 1024,
    "/api/audio/upload": 100 * 1024 * 1024,
    "/api/apk/upload": 300 * 1024 * 1024,
    "/api/text/analyze": 50 * 1024 * 1024,
    "/api/provenance/analyze": 50 * 1024 * 1024,
    "/api/automation/triage": 100 * 1024 * 1024,
}
MULTIPART_OVERHEAD = 1024 * 1024


class _RequestBodyTooLarge(Exception):
    pass


class RequestBodyLimitMiddleware:
    """Reject oversized multipart requests before Starlette spools them."""

    def __init__(
        self,
        app: Callable[..., Any],
        limits: dict[str, int] | None = None,
        multipart_overhead: int = MULTIPART_OVERHEAD,
    ):
        self.app = app
        self.limits = limits or UPLOAD_LIMITS
        self.multipart_overhead = max(0, int(multipart_overhead))

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or scope.get("path") not in self.limits:
            await self.app(scope, receive, send)
            return

        path = scope["path"]
        request_limit = self.limits[path] + self.multipart_overhead
        headers = {key.lower(): value for key, value in scope.get("headers", [])}
        declared_length = headers.get(b"content-length")
        if declared_length:
            try:
                if int(declared_length) > request_limit:
                    await JSONResponse(
                        status_code=413,
                        content={"detail": "Request body exceeds the upload limit."},
                    )(scope, receive, send)
                    return
            except ValueError:
                await JSONResponse(
                    status_code=400,
                    content={"detail": "Invalid Content-Length header."},
                )(scope, receive, send)
                return

        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message.get("type") == "http.request":
                received += len(message.get("body", b""))
                if received > request_limit:
                    raise _RequestBodyTooLarge
            return message

        try:
            await self.app(scope, limited_receive, send)
        except _RequestBodyTooLarge:
            await JSONResponse(
                status_code=413,
                content={"detail": "Request body exceeds the upload limit."},
            )(scope, receive, send)


class InMemoryRateLimitMiddleware:
    """Per-process abuse throttling for the local/demo deployment.

    Production deployments should use a shared limiter at the reverse proxy or
    a distributed store. Limits intentionally apply by remote address and route.
    """

    ROUTE_LIMITS = {
        "/auth/login": (30, 60),
        "/auth/register": (15, 60),
        "/api/analysis/upload": (12, 60),
        "/api/video/upload": (4, 60),
        "/api/audio/upload": (8, 60),
        "/api/apk/upload": (3, 60),
        "/api/text/analyze": (12, 60),
        "/api/provenance/analyze": (12, 60),
        "/api/automation/triage": (10, 60),
        "/api/automation/demo/seed": (10, 60),
    }
    CONCURRENCY_LIMITS = {
        "/api/analysis/upload": 2,
        "/api/video/upload": 1,
        "/api/audio/upload": 2,
        "/api/apk/upload": 1,
        "/api/text/analyze": 2,
        "/api/provenance/analyze": 2,
        "/api/automation/triage": 3,
    }

    def __init__(self, app: Callable[..., Any]):
        self.app = app
        self._events: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        self._requests_since_cleanup = 0
        self._in_flight: dict[str, int] = defaultdict(int)

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return
        policy = self.ROUTE_LIMITS.get(scope.get("path", ""))
        if policy is None:
            await self.app(scope, receive, send)
            return

        limit, window = policy
        client = scope.get("client")
        address = str(client[0]) if client else "unknown"
        key = (address, scope["path"])
        path = scope["path"]
        now = time.monotonic()
        with self._lock:
            events = self._events[key]
            cutoff = now - window
            while events and events[0] <= cutoff:
                events.popleft()
            if len(events) >= limit:
                retry_after = max(1, int(window - (now - events[0])))
                limited = True
            else:
                events.append(now)
                retry_after = 0
                limited = False
            self._requests_since_cleanup += 1
            if self._requests_since_cleanup >= 512:
                self._requests_since_cleanup = 0
                for stale_key, stale_events in list(self._events.items()):
                    while stale_events and stale_events[0] <= cutoff:
                        stale_events.popleft()
                    if not stale_events:
                        self._events.pop(stale_key, None)
            concurrency_limit = self.CONCURRENCY_LIMITS.get(path)
            busy = bool(concurrency_limit and self._in_flight[path] >= concurrency_limit)
            if not limited and not busy and concurrency_limit:
                self._in_flight[path] += 1
        if limited:
            await JSONResponse(
                status_code=429,
                content={"detail": "Too many requests. Please wait before retrying."},
                headers={"Retry-After": str(retry_after)},
            )(scope, receive, send)
            return
        if busy:
            await JSONResponse(
                status_code=503,
                content={"detail": "This analysis service is at its local concurrency limit. Retry shortly."},
                headers={"Retry-After": "2"},
            )(scope, receive, send)
            return
        try:
            await self.app(scope, receive, send)
        finally:
            if concurrency_limit:
                with self._lock:
                    self._in_flight[path] = max(0, self._in_flight[path] - 1)


class ChatRateLimitMiddleware:
    """Bound concurrent and repeated streaming generations per client address."""

    def __init__(self, app: Callable[..., Any]):
        self.app = app
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._in_flight: dict[str, int] = defaultdict(int)
        self._lock = threading.Lock()
        self._window_seconds = 60
        try:
            from backend.app.services.chat_config import get_chat_settings

            self._limit = get_chat_settings().requests_per_minute
        except Exception:
            self._limit = 12
        self._max_concurrent = 3

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if (
            scope.get("type") != "http"
            or scope.get("method") != "POST"
            or not (
                path == "/api/chat/diagnostics/check"
                or (path.startswith("/api/chat/conversations/") and (path.endswith("/messages") or path.endswith("/regenerate")))
            )
        ):
            await self.app(scope, receive, send)
            return

        client = scope.get("client")
        address = str(client[0]) if client else "unknown"
        now = time.monotonic()
        with self._lock:
            events = self._events[address]
            cutoff = now - self._window_seconds
            while events and events[0] <= cutoff:
                events.popleft()
            limited = len(events) >= self._limit
            busy = self._in_flight[address] >= self._max_concurrent
            if not limited and not busy:
                events.append(now)
                self._in_flight[address] += 1
        if limited:
            await JSONResponse(
                status_code=429,
                content={"detail": "Too many chat provider requests. Please wait before retrying."},
                headers={"Retry-After": "60"},
            )(scope, receive, send)
            return
        if busy:
            await JSONResponse(
                status_code=503,
                content={"detail": "The assistant is busy for this client. Retry shortly."},
                headers={"Retry-After": "2"},
            )(scope, receive, send)
            return
        try:
            await self.app(scope, receive, send)
        finally:
            with self._lock:
                self._in_flight[address] = max(0, self._in_flight[address] - 1)
