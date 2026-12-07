import asyncio
import time
import uuid
from collections import defaultdict, deque
from fastapi import Request
from fastapi.responses import JSONResponse

_events: dict[tuple[str, str], deque[float]] = defaultdict(deque)
_lock = asyncio.Lock()

async def rate_limit_middleware(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    request.state.request_id = request_id
    path = request.url.path
    if path.startswith(("/health", "/docs", "/openapi.json")):
        return await call_next(request)
    ip = request.client.host if request.client else "unknown"
    if path.endswith(("/auth/login", "/auth/register", "/auth/refresh")):
        scope, limit, window = "auth", 12, 60
    elif path.endswith(("/images/upload", "/verification")):
        scope, limit, window = "upload", 20, 3600
    else:
        scope, limit, window = "api", 300, 60
    key = (ip, scope); now = time.monotonic()
    async with _lock:
        queue = _events[key]
        while queue and queue[0] <= now - window:
            queue.popleft()
        if len(queue) >= limit:
            retry_after = max(1, int(window - (now - queue[0])))
            return JSONResponse(status_code=429, content={"detail": "Rate limit exceeded", "code": "rate_limit_exceeded", "request_id": request_id}, headers={"Retry-After": str(retry_after), "X-Request-ID": request_id})
        queue.append(now)
        if len(_events) > 10_000:
            for stale in [key for key, values in _events.items() if not values or values[-1] < now - 3600][:1000]:
                _events.pop(stale, None)
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Cache-Control", "no-store")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault("X-Request-ID", request_id)
    return response
