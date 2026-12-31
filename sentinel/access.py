"""Single-operator credentials for the loopback-only review deployment."""
import base64
import hmac
import os

from fastapi.responses import Response


def protect(app):
    password = os.getenv("SENTINEL_PASSWORD", "")
    expected = b"Basic " + base64.b64encode(("reviewer:" + password).encode())

    @app.middleware("http")
    async def authenticate(request, call_next):
        if request.url.path == "/live" and request.method == "GET":
            return await call_next(request)
        supplied = request.headers.get("authorization", "").encode()
        if len(password) < 32 or not hmac.compare_digest(supplied, expected):
            return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="SentinelOps"'})
        if request.headers.get("sec-fetch-site") == "cross-site":
            return Response(status_code=403)
        if request.method not in {"GET", "HEAD"} and request.headers.get("content-type","").split(";")[0] != "application/json":
            return Response(status_code=415)
        response = await call_next(request)
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response
