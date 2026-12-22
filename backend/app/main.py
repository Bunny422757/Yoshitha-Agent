import asyncio
import secrets
import httpx2
from contextlib import asynccontextmanager
from time import perf_counter
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api import router
from app.billing import router as billing_router
from app.campaigns import router as campaign_router
from app.config import Settings
from app.database import SCHEMA_REVISION, create_database
from app.knowledge.embedding import local_encoder
from app.knowledge.routes import router as knowledge_router
from app.lead_intake import router as lead_router
from app.observability import configure_logging
from app.providers import mock_providers
from app.security import PASSWORD_HASHER
from app.telephony.config import TelephonySettings
from app.telephony.routes import router as telephone_router
from app.telephony.service import TelephoneService
from app.telephony.websocket import router as telephone_media_router
from app.voice.adapters import providers_for, sarvam_tls_context
from app.voice.config import VoiceSettings
from app.voice.routes import router as voice_router


def create_app(settings: Settings | None = None, voice_settings: VoiceSettings | None = None,
               phone_settings: TelephonySettings | None = None) -> FastAPI:
    settings = settings or Settings()
    voice_settings = voice_settings or VoiceSettings()
    voice_settings.validate_pilot(settings.environment)
    if voice_settings.mode == "live" and settings.environment == "local" and any(
        urlsplit(origin).hostname not in {"localhost", "127.0.0.1", "::1"} for origin in settings.allowed_origins
    ):
        raise ValueError("The live browser pilot requires loopback browser origins")
    phone_settings = phone_settings or TelephonySettings()
    logger = configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine, app.state.sessions = create_database(settings)
        app.state.engine = engine
        app.state.redis = Redis.from_url(str(settings.redis_url), socket_connect_timeout=2, socket_timeout=2)
        app.state.dummy_hash = await asyncio.to_thread(PASSWORD_HASHER.hash, secrets.token_urlsafe(32))
        app.state.password_slots = asyncio.Semaphore(4)
        app.state.providers = mock_providers(settings.llm_model)
        worker = None
        try:
            app.state.knowledge_encoder = await asyncio.to_thread(local_encoder)
            app.state.knowledge_parser_slots = asyncio.Semaphore(2)
            app.state.knowledge_crawl_lock = asyncio.Lock()
            async with httpx2.AsyncClient(base_url="https://api.sarvam.ai", follow_redirects=False, trust_env=False,
                                          verify=sarvam_tls_context(voice_settings),
                                          limits=httpx2.Limits(max_connections=16, max_keepalive_connections=8),
                                          timeout=voice_settings.provider_timeout_seconds) as voice_http:
                app.state.voice_settings = voice_settings
                app.state.voice_providers = providers_for(voice_settings, voice_http)
                app.state.phone_voice = VoiceSettings(mode="mock", llm_provider="mock", coforge_enabled=False,
                    duration_seconds=phone_settings.call_seconds, input_rate=8000, output_rate=24000,
                    session_budget_inr=max(phone_settings.voice_reserve_inr, 0.000001))
                app.state.phone_voice_providers = providers_for(app.state.phone_voice, voice_http)
                app.state.telephone = TelephoneService(app.state.sessions, app.state.redis, settings.redis_namespace,
                                                       phone_settings, logger)
                worker = asyncio.create_task(app.state.telephone.worker())
                yield
        finally:
            if worker:
                worker.cancel()
                await asyncio.gather(worker, return_exceptions=True)
            await app.state.redis.aclose()
            await engine.dispose()

    app = FastAPI(title="Yoshitha Agent", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.add_middleware(CORSMiddleware, allow_origins=settings.allowed_origins,
                       allow_credentials=True, allow_methods=["GET", "POST"], allow_headers=["Content-Type", "X-Document-Name"])
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.trusted_hosts)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, _error: RequestValidationError):
        return JSONResponse({"detail": "Invalid request data"}, status_code=422)

    @app.middleware("http")
    async def request_metadata(request: Request, call_next):
        start = perf_counter()
        request_id = uuid4().hex
        level = "info"
        event = "request"
        try:
            response = await call_next(request)
        except (RedisError, SQLAlchemyError):
            level, event = "warning", "dependency_error"
            response = JSONResponse({"detail": "Service temporarily unavailable"}, status_code=503)
        except Exception:
            level, event = "error", "request_error"
            response = JSONResponse({"detail": "Internal server error"}, status_code=500)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        getattr(logger, level)(event, extra={
            "event": event, "request_id": request_id,
            "route": getattr(request.scope.get("route"), "path", "unmatched"),
            "status": response.status_code, "duration_ms": round((perf_counter() - start) * 1000, 2),
        })
        return response

    @app.get("/health/live")
    async def live():
        return {"status": "live"}

    @app.get("/health/ready")
    async def ready(request: Request):
        async def postgres() -> bool:
            try:
                async with asyncio.timeout(3), request.app.state.engine.connect() as connection:
                    versions = await connection.scalars(text("SELECT version_num FROM alembic_version"))
                    vector = await connection.scalar(text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')"))
                    role_safe = await connection.scalar(text(
                        "SELECT NOT (rolsuper OR rolbypassrls) FROM pg_roles WHERE rolname = current_user"
                    ))
                    return versions.all() == [SCHEMA_REVISION] and bool(vector and role_safe)
            except (SQLAlchemyError, TimeoutError):
                return False

        async def redis() -> bool:
            try:
                async with asyncio.timeout(3):
                    return bool(await request.app.state.redis.ping())
            except (RedisError, TimeoutError):
                return False

        db_ok, cache_ok = await asyncio.gather(postgres(), redis())
        available = db_ok and cache_ok
        return JSONResponse({"status": "ready" if available else "unavailable",
                             "checks": {"postgres": db_ok, "redis": cache_ok}},
                            status_code=200 if available else 503)

    app.include_router(router)
    app.include_router(lead_router)
    app.include_router(billing_router)
    app.include_router(campaign_router)
    app.include_router(voice_router)
    app.include_router(knowledge_router)
    app.include_router(telephone_router)
    app.include_router(telephone_media_router)
    return app
