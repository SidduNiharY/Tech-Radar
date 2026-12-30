"""Hardened `voice-live` FastAPI signalling server (Phase 9 Task 3 & Phase 12 Task 5).

Security invariants (SEC-02, SEC-03, SEC-27, SEC-51):
- Binds strictly to loopback (`127.0.0.1:7860`) even under the documented `host_network`
  exception; non-loopback bind addresses are refused at config validation time.
- Enforces the SEC-51 Host allowlist (`127.0.0.1:7860`, `localhost:7860`, plus configured
  Tailscale hostname) BEFORE authentication or routing: any foreign, missing, or duplicate
  `Host` header returns `400 Bad Request`.
- Enforces `voice_live_token` (`X-Voice-Token`) when configured (`401` on failure) and
  Tailscale Serve owner identity (`Tailscale-User-Login`) when `owner_login` is configured
  (`403` on failure; fails closed with `503` in production if owner is unset/placeholder).
- Enforces single-session GPU lease (`409` if another device already holds the lease) and
  caps signalling request bodies at 64 KB (`413`).
- Runs directly via `python -m techradar.voice_live.server`.
"""

from __future__ import annotations

import logging
import os
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from techradar.voice_live.echo import EchoFilter
from techradar.voice_live.identity import (
    DEFAULT_VOICE_LIVE_PORT,
    PLACEHOLDER_OWNER,
    build_allowed_hosts,
    host_ok,
    load_voice_live_token,
    owner_ok,
    same_origin_tailscale_browser_ok,
    token_ok,
)
from techradar.voice_live.jarvis_mode import ApiVoiceClient, GpuLeaseCoordinator
from techradar.voice_live.pipeline import (
    DEFAULT_LOOPBACK_OLLAMA,
    OfferAnswer,
    OfferRequest,
    PipecatVoicePipeline,
    PipelineUnavailableError,
    VoicePipeline,
    validate_loopback_ollama_url,
)
from techradar.voice_live.session_files import SessionWriter, validate_session_id

logger = logging.getLogger(__name__)

LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "::1", "localhost"})
MAX_OFFER_BODY_BYTES = 65_536


class EndSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    partial: bool = False


class VoiceLiveConfig(BaseModel):
    """Validated runtime configuration for `VoiceLiveServer`."""

    model_config = ConfigDict(frozen=True)

    host: str = "127.0.0.1"
    port: int = Field(default=DEFAULT_VOICE_LIVE_PORT, ge=1, le=65535)
    allowed_hosts: tuple[str, ...] = ("127.0.0.1:7860", "localhost:7860")
    public_origin: str | None = None
    owner_login: str | None = None
    voice_live_token: str | None = None
    data_dir: Path = Path("/data/voice-live")
    ollama_base_url: str = DEFAULT_LOOPBACK_OLLAMA
    api_voice_sock: Path = Path("/run/techradar/api.sock")
    env: Literal["dev", "prod"] = "prod"
    lease_ttl_s: float = Field(default=120.0, gt=0.0, le=3600.0)

    @field_validator("host")
    @classmethod
    def _must_be_loopback(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if cleaned not in LOOPBACK_HOSTS:
            raise ValueError(f"SEC-02/SEC-03: voice-live must bind to loopback only, refused {v!r}")
        return cleaned

    @field_validator("ollama_base_url")
    @classmethod
    def _must_be_loopback_ollama(cls, v: str) -> str:
        return validate_loopback_ollama_url(v)

    @classmethod
    def from_env(cls) -> VoiceLiveConfig:
        env_raw = os.environ.get("TR_ENV", "prod").strip().lower()
        env: Literal["dev", "prod"] = "dev" if env_raw == "dev" else "prod"
        host = os.environ.get("TR_VOICE_LIVE_HOST", "127.0.0.1")
        port = int(os.environ.get("TR_VOICE_LIVE_PORT", str(DEFAULT_VOICE_LIVE_PORT)))
        raw_extra = os.environ.get("TR_ALLOWED_HOSTS", "")
        extra_hosts = tuple(h.strip() for h in raw_extra.split(",") if h.strip())
        public_origin = os.environ.get("TR_PUBLIC_ORIGIN") or None
        allowed = build_allowed_hosts(
            port=port,
            tailscale_hosts=extra_hosts,
            public_origin=public_origin,
        )
        owner_login = os.environ.get("TR_OWNER_LOGIN", "").strip() or None
        secrets_dir = Path(os.environ.get("TR_SECRETS_DIR", "/run/secrets"))
        token = load_voice_live_token(secrets_dir)
        data_dir = Path(
            os.environ.get(
                "TR_VOICE_LIVE_DIR",
                str(Path(os.environ.get("TR_DATA_DIR", "/data")) / "voice-live"),
            )
        )
        ollama_url = os.environ.get("TR_OLLAMA_BASE_URL", DEFAULT_LOOPBACK_OLLAMA)
        api_sock = Path(os.environ.get("TR_API_VOICE_SOCK", "/run/techradar/api.sock"))
        return cls(
            host=host,
            port=port,
            allowed_hosts=allowed,
            public_origin=public_origin,
            owner_login=owner_login,
            voice_live_token=token,
            data_dir=data_dir,
            ollama_base_url=ollama_url,
            api_voice_sock=api_sock,
            env=env,
        )


class _StrictHostMiddleware:
    """Reject any missing, duplicate, or foreign `Host` header with 400 (SEC-51)."""

    def __init__(self, app: ASGIApp, allowed_hosts: tuple[str, ...]) -> None:
        self.app = app
        self.allowed_hosts = allowed_hosts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        host_values = [
            val.decode("latin-1") for name, val in scope.get("headers", ()) if name == b"host"
        ]
        if len(host_values) != 1 or not host_ok(host_values[0], self.allowed_hosts):
            await JSONResponse({"detail": "Invalid Host header"}, status_code=400)(
                scope, receive, send
            )
            return
        await self.app(scope, receive, send)


class _BodyLimitMiddleware:
    """Enforce a hard byte cap on signalling requests before FastAPI parses JSON."""

    def __init__(self, app: ASGIApp, max_body: int = MAX_OFFER_BODY_BYTES) -> None:
        self.app = app
        self.max_body = max_body

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        for name, value in scope.get("headers", ()):
            if name == b"content-length":
                if not value.isdigit():
                    await JSONResponse({"detail": "Bad request"}, status_code=400)(
                        scope, receive, send
                    )
                    return
                if int(value) > self.max_body:
                    await JSONResponse({"detail": "Request body too large"}, status_code=413)(
                        scope, receive, send
                    )
                    return
        body = bytearray()
        while True:
            msg = await receive()
            if msg["type"] != "http.request":
                return
            body.extend(msg.get("body", b""))
            if len(body) > self.max_body:
                await JSONResponse({"detail": "Request body too large"}, status_code=413)(
                    scope, receive, send
                )
                return
            if not msg.get("more_body", False):
                break
        sent = False

        async def replay() -> Message:
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


async def _validation_error(_request: Request, exc: Exception) -> JSONResponse:
    errors = exc.errors() if isinstance(exc, RequestValidationError) else []
    detail = [
        {
            "loc": list(e.get("loc", ())),
            "msg": str(e.get("msg", "")),
            "type": str(e.get("type", "")),
        }
        for e in errors
    ]
    return JSONResponse({"detail": detail}, status_code=422)


async def _internal_error(_request: Request, exc: Exception) -> JSONResponse:
    logger.error("unhandled voice-live error: %s", type(exc).__name__)
    return JSONResponse({"detail": "Internal error"}, status_code=500)


class VoiceLiveServer:
    """Hardened FastAPI signalling server and session coordinator for `voice-live`."""

    def __init__(
        self,
        config: VoiceLiveConfig,
        *,
        pipeline: VoicePipeline | None = None,
        lease: GpuLeaseCoordinator | None = None,
        echo_filter: EchoFilter | None = None,
        api_client: ApiVoiceClient | None = None,
    ) -> None:
        self.config = config
        self.echo_filter = echo_filter if echo_filter is not None else EchoFilter()
        self.lease = lease if lease is not None else GpuLeaseCoordinator(ttl_s=config.lease_ttl_s)
        self.pipeline: VoicePipeline = (
            pipeline
            if pipeline is not None
            else PipecatVoicePipeline(
                ollama_base_url=config.ollama_base_url,
                echo_filter=self.echo_filter,
                on_session_disconnected=self._on_session_disconnected,
            )
        )
        self.api_client = api_client
        self._writers: dict[str, SessionWriter] = {}
        self.app = self._build_app()

    async def _on_session_disconnected(self, session_id: str) -> None:
        """Auto-release the GPU lease when a WebRTC peer drops without calling /end."""
        writer = self._writers.pop(session_id, None)
        if writer is not None and not writer.closed:
            writer.close(partial=True)
        self.lease.release(session_id)

    def _authorize_request(self, request: Request) -> None:
        headers = request.headers
        # Same-origin Tailscale Serve browser sessions authenticate via Tailscale-User-Login
        # + strict Host + exact Origin + X-TR-Request: 1 (SEC-27/51/54) without exposing a
        # server secret to browser JS. Direct/loopback callers must still present X-Voice-Token.
        browser_ok = same_origin_tailscale_browser_ok(headers, self.config.public_origin)
        if (
            self.config.voice_live_token is not None
            and not browser_ok
            and not token_ok(headers, self.config.voice_live_token)
        ):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")

        owner = self.config.owner_login
        if self.config.env == "prod" and (not owner or owner == PLACEHOLDER_OWNER):
            logger.error("voice-live refused request: owner_login not configured in prod")
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="Service unavailable")
        if owner is not None and not owner_ok(headers, owner):
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Forbidden")

    def _build_app(self) -> FastAPI:
        server = self
        is_prod = self.config.env == "prod"

        @asynccontextmanager
        async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
            yield
            await server.shutdown()

        app = FastAPI(
            title="TechRadar Voice-Live",
            version="0.1.0",
            docs_url=None if is_prod else "/docs",
            redoc_url=None if is_prod else "/redoc",
            openapi_url=None if is_prod else "/openapi.json",
            exception_handlers={
                RequestValidationError: _validation_error,
                Exception: _internal_error,
            },
            lifespan=lifespan,
        )

        # Last middleware added runs FIRST: Host allowlist (SEC-51) -> Body cap -> routes.
        app.add_middleware(_BodyLimitMiddleware, max_body=MAX_OFFER_BODY_BYTES)
        app.add_middleware(_StrictHostMiddleware, allowed_hosts=self.config.allowed_hosts)

        @app.get("/healthz")
        async def healthz() -> dict[str, Any]:
            return {
                "ok": True,
                "lease_held": server.lease.is_held(),
                "active_sessions": len(server._writers),
            }

        @app.post("/api/offer", response_model=OfferAnswer)
        async def offer_endpoint(request: Request, body: OfferRequest) -> OfferAnswer:
            server._authorize_request(request)
            raw_sid = body.session_id or f"live-{secrets.token_hex(12)}"
            try:
                sid = validate_session_id(raw_sid)
            except ValueError:
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST, detail="Invalid session_id"
                ) from None

            if not server.lease.acquire(sid):
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    detail="Jarvis is already talking on another device.",
                )

            try:
                writer = SessionWriter(server.config.data_dir, sid, mode=body.brief.mode)
            except ValueError, OSError:
                server.lease.release(sid)
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST, detail="Invalid session path"
                ) from None

            try:
                answer = await server.pipeline.handle_offer(body, writer)
            except ValueError as exc:
                writer.close(partial=True)
                server.lease.release(sid)
                raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None
            except PipelineUnavailableError as exc:
                writer.close(partial=True)
                server.lease.release(sid)
                logger.warning("voice-live pipeline unavailable: %s", exc)
                raise HTTPException(
                    status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Voice pipeline unavailable",
                ) from None
            except Exception:
                writer.close(partial=True)
                server.lease.release(sid)
                raise

            server._writers[sid] = writer
            return answer

        @app.post("/api/sessions/{session_id}/end", status_code=status.HTTP_204_NO_CONTENT)
        async def end_session_endpoint(
            session_id: str,
            request: Request,
            body: EndSessionRequest | None = None,
        ) -> Response:
            server._authorize_request(request)
            try:
                sid = validate_session_id(session_id)
            except ValueError:
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST, detail="Invalid session_id"
                ) from None

            writer = server._writers.pop(sid, None)
            if writer is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Session not found")

            partial_flag = body.partial if body is not None else False
            try:
                await server.pipeline.end_session(sid, partial=partial_flag)
            finally:
                if not writer.closed:
                    writer.close(partial=partial_flag)
                server.lease.release(sid)
            return Response(status_code=status.HTTP_204_NO_CONTENT)

        return app

    async def shutdown(self) -> None:
        """Close all open sessions as partial, release GPU lease, and close resources."""
        await self.pipeline.close()
        for sid, writer in list(self._writers.items()):
            if not writer.closed:
                writer.close(partial=True)
            self.lease.release(sid)
        self._writers.clear()
        if self.api_client is not None:
            await self.api_client.aclose()

    def run(self) -> None:
        """Start the uvicorn HTTP signalling server bound strictly to loopback."""
        import uvicorn

        uvicorn.run(
            self.app,
            host=self.config.host,
            port=self.config.port,
            proxy_headers=False,
        )


def create_app(
    config: VoiceLiveConfig | None = None,
    *,
    pipeline: VoicePipeline | None = None,
    lease: GpuLeaseCoordinator | None = None,
) -> FastAPI:
    """Create the FastAPI app for `voice-live`."""
    cfg = config if config is not None else VoiceLiveConfig.from_env()
    return VoiceLiveServer(cfg, pipeline=pipeline, lease=lease).app


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    config = VoiceLiveConfig.from_env()
    server = VoiceLiveServer(config)
    server.run()


if __name__ == "__main__":
    main()


__all__ = [
    "LOOPBACK_HOSTS",
    "MAX_OFFER_BODY_BYTES",
    "EndSessionRequest",
    "VoiceLiveConfig",
    "VoiceLiveServer",
    "create_app",
    "main",
]
