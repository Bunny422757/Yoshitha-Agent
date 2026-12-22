import asyncio
from contextlib import suppress
from uuid import uuid4

from anyio import CancelScope
from fastapi import APIRouter, HTTPException, Request, WebSocket
from pydantic import ValidationError
from starlette.websockets import WebSocketDisconnect

from app.agent_configuration import agent_configuration, apply_voice_policy
from app.database import set_tenant
from app.knowledge.retrieval import retrieve
from app.models import Agent
from app.security import COOKIE, TOKEN_PATTERN, CurrentUser, DB, current_principal
from app.voice.engine import START, SessionExit, VoiceSession
from app.voice.pilot import committed_budget, pilot_workspace, reserve_session
from app.telephony.service import row

router = APIRouter(prefix="/api/v1/voice")

# Lease acquisition and expiry are atomic across workers. Use Redis time across hosts.
ACQUIRE = """
local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
local ttl = tonumber(ARGV[1])
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now)
redis.call('ZREMRANGEBYSCORE', KEYS[2], '-inf', now)
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[2]) or redis.call('ZCARD', KEYS[2]) >= tonumber(ARGV[3]) then
    return 0
end
if tonumber(redis.call('GET', KEYS[3]) or '0') >= tonumber(ARGV[4]) then return 0 end
redis.call('INCR', KEYS[3])
redis.call('EXPIRE', KEYS[3], 60, 'NX')
for i = 1, 2 do
    redis.call('ZADD', KEYS[i], now + ttl, ARGV[5])
    redis.call('PEXPIRE', KEYS[i], ttl)
end
return 1
"""


@router.get("/options")
async def voice_options(request: Request, principal: CurrentUser, db: DB):
    config = request.app.state.voice_settings
    enabled = principal.role in {"admin", "operator"}
    availability, limitation = "mock", None
    if config.mode == "live":
        enabled = await pilot_workspace(db, principal, config)
        availability = "configured"
        if not enabled:
            limitation = "Live speech requires an administrator in the authorized pilot workspace."
        elif await request.app.state.redis.exists(f"{request.app.state.settings.redis_namespace}:voice:sarvam:pause"):
            enabled, availability = False, "paused"
            limitation = "Sarvam admission is paused after a provider error. Check account access and try again later."
        elif await committed_budget(db, principal.organization_id, config) + config.session_budget_inr > config.pilot_budget_inr:
            enabled, availability = False, "budget_exhausted"
            limitation = "The authorized voice pilot budget has been fully reserved."
    llm = "local" if config.mode == "live" and config.selected_llm == "mock" else config.selected_llm
    return {"enabled": enabled, "mode": config.mode, "llm_provider": llm,
            "provider_availability": availability, "limitation": limitation,
            "stt_model": config.stt_model if config.mode == "live" else None,
            "tts_model": config.tts_model if config.mode == "live" else None,
            "llm_model": config.llm_model if llm == "sarvam" else None,
            "languages": config.languages, "voices": list(config.voices), "duration_seconds": config.duration_seconds}


@router.websocket("/session")
async def browser_voice(ws: WebSocket):
    state = ws.app.state
    settings, config, cache = state.settings, state.voice_settings, state.redis
    token = ws.cookies.get(COOKIE, "")
    origins = ws.headers.getlist("origin")
    if len(origins) != 1 or origins[0] not in settings.allowed_origins or not TOKEN_PATTERN.fullmatch(token):
        await ws.close(code=1008)
        return
    try:
        async with asyncio.timeout(5), state.sessions() as db:
            principal = await current_principal(ws, db)
            if config.mode == "live" and not await pilot_workspace(db, principal, config):
                raise HTTPException(403)
    except HTTPException:
        await ws.close(code=1008)
        return
    except Exception:
        await ws.close(code=1013)
        return
    if principal.role not in {"admin", "operator"}:
        await ws.close(code=1008)
        return
    prefix = f"{settings.redis_namespace}:voice"
    user_scope = f"{principal.organization_id}:{principal.user_id}"
    user_key, org_key = f"{prefix}:user:{user_scope}", f"{prefix}:org:{principal.organization_id}"
    rate_key = f"{prefix}:starts:{user_scope}"
    identifier = uuid4().hex
    pause_key = f"{prefix}:sarvam:pause"
    try:
        if config.mode == "live" and await cache.exists(pause_key):
            await ws.accept()
            await ws.send_json({"type": "closed", "state": "error",
                                "message": "Sarvam admission is paused. Check account access and try again later."})
            await ws.close(code=1008)
            return
        active = await cache.eval(ACQUIRE, 3, user_key, org_key, rate_key,
                                  (config.duration_seconds + 25) * 1000, config.concurrent_user,
                                  1 if config.mode == "live" else config.concurrent_org, config.starts_per_minute, identifier)
    except Exception:
        await ws.close(code=1013)
        return
    if not active:
        await ws.accept()
        await ws.send_json({"type": "closed", "message": "The workspace voice session limit has been reached."})
        await ws.close(code=1008)
        return
    engine = None
    auth_task = None
    disconnected = False
    code = 1000
    message = "Conversation ended."
    try:
        await ws.accept()
        async with asyncio.timeout(7):
            payload = await ws.receive_text()
            if len(payload) > 2048:
                raise SessionExit("Voice session setup is too large.", 1009)
            start = START.validate_json(payload)
        if start.voice not in config.voices or (start.language != "auto" and start.language not in config.languages):
            raise SessionExit("Choose a supported language and voice.", 1008)
        profile, agent = None, None
        if start.agent_id:
            async with asyncio.timeout(4), state.sessions() as db:
                await set_tenant(db, principal.organization_id)
                agent = await row(db, Agent, principal.organization_id, start.agent_id)
            if not agent or not agent.active:
                raise SessionExit("This agent is unavailable in your workspace.", 1008)
            profile = agent_configuration(agent)
            provider = "sarvam" if config.mode == "live" else "mock"
            if profile.voice_provider not in {"workspace", provider}:
                raise SessionExit("Enable the agent's configured voice provider in this workspace.", 1008)
            if start.language != "auto" and start.language not in profile.supported_languages:
                raise SessionExit("Choose a language supported by this agent.", 1008)
            if profile.voice:
                if profile.voice not in config.voices:
                    raise SessionExit("The configured agent voice is unavailable.", 1008)
                start.voice = profile.voice
        if config.mode == "live":
            if not start.live_consent:
                raise SessionExit("Confirm the use of synthetic or authorized pilot speech before starting.", 1008)
            if not await reserve_session(state.sessions, principal, config, identifier):
                raise SessionExit("The authorized voice pilot budget has been fully reserved.", 1008)
        if profile:
            config = apply_voice_policy(config, profile)

        async def knowledge(query, language, context_id):
            async with asyncio.timeout(1.25), state.sessions() as db:
                await set_tenant(db, principal.organization_id)
                result = await retrieve(db, principal.organization_id, principal.user_id, query, language,
                                        project_id=agent.project_id if agent else None,
                                        context_id=context_id, encoder=state.knowledge_encoder)
                await db.commit()
                return result

        engine = VoiceSession(ws, config, state.voice_providers, start, knowledge=knowledge, agent_profile=profile)
        if agent and start.language == "auto":
            engine.dialogue.language = agent.language

        async def verify_session():
            while True:
                await asyncio.sleep(10)
                try:
                    async with asyncio.timeout(4), state.sessions() as db:
                        latest = await current_principal(ws, db)
                    if ((latest.user_id, latest.organization_id) == (principal.user_id, principal.organization_id)
                            and latest.role in ({"admin"} if config.mode == "live" else {"admin", "operator"})):
                        continue
                except Exception:
                    pass
                engine.finish("Sign in again to use the Voice Playground.", 1008)
                return

        auth_task = asyncio.create_task(verify_session())
        await engine.run()
    except SessionExit as error:
        code, message = error.code, error.reason
    except (ValidationError, KeyError):
        code, message = 1003, "Invalid session setup. Select a language and voice, then retry."
    except WebSocketDisconnect:
        disconnected = True
    except asyncio.CancelledError:
        disconnected = True
        raise
    except TimeoutError:
        code, message = 1013, "Voice connection timed out. Start a new session."
    except Exception:
        code, message = 1011, "Voice connection failed. Start a new session."
    finally:
        with CancelScope(shield=True):
            if auth_task:
                auth_task.cancel()
                await asyncio.gather(auth_task, return_exceptions=True)
            with suppress(Exception):
                async with asyncio.timeout(2):
                    async with cache.pipeline(transaction=True) as batch:
                        if engine and engine.provider_pause:
                            batch.set(pause_key, "1", ex=engine.provider_pause)
                        await batch.zrem(user_key, identifier).zrem(org_key, identifier).execute()
            if not disconnected:
                with suppress(Exception):
                    async with asyncio.timeout(2):
                        final = {"type": "closed", "message": message, "state": "complete" if code == 1000 else "error"}
                        if engine:
                            final["usage"] = engine.usage_snapshot()
                        await ws.send_json(final)
                        await ws.close(code=code)
