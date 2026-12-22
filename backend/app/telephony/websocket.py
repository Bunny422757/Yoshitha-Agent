import asyncio
from contextlib import suppress
from re import search
from uuid import UUID, uuid4

from anyio import CancelScope
from fastapi import APIRouter, HTTPException, WebSocket
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError
from starlette.websockets import WebSocketDisconnect

from app.agent_configuration import agent_configuration, apply_voice_policy
from app.database import set_tenant
from app.knowledge.retrieval import retrieve
from app.knowledge.text import normalize
from app.models import Agent, CallSession, TranscriptTurn
from app.security import audit, current_principal
from app.telephony.lifecycle import TERMINAL, now
from app.telephony.media import TelephoneTransport, stream_start, unpack_message
from app.telephony.models import TelephoneCall
from app.telephony.queue import UNLOCK
from app.telephony.service import event, outcome, row
from app.voice.engine import SessionExit, Start, VoiceSession

router = APIRouter(prefix="/api/v1/telephony")
GREET = {
    "en-IN": "Hello, I’m Yoshitha Infra’s AI assistant. Are you happy to continue? You can choose Telugu, Hindi or English.",
    "te-IN": "నమస్కారం. నేను యోషిత ఇన్‌ఫ్రా ఏఐ సహాయకుడిని. సంభాషణ కొనసాగించవచ్చా? తెలుగు, హిందీ లేదా ఇంగ్లీష్ ఎంచుకోండి.",
    "hi-IN": "नमस्ते। मैं योषिता इन्फ्रा का एआई सहायक हूँ। क्या हम आगे बात कर सकते हैं? तेलुगू, हिंदी या अंग्रेज़ी चुन सकते हैं।",
}
CONTINUE = {"en-IN": "Thanks. How can I help with your property enquiry?",
            "te-IN": "ధన్యవాదాలు. స్థలానికి సంబంధించిన ఏ సమాచారం కావాలి?",
            "hi-IN": "धन्यवाद। प्रॉपर्टी के बारे में आपको क्या जानकारी चाहिए?"}
END = {"en-IN": "Thank you for your time.", "te-IN": "మీ సమయానికి ధన్యవాదాలు.", "hi-IN": "आपके समय के लिए धन्यवाद।"}
PENDING = {"en-IN": "I’ve recorded your request for our team. They’ll need to confirm the next step.",
           "te-IN": "మీ అభ్యర్థనను మా బృందం కోసం నమోదు చేశాను. తదుపరి చర్యను వారు నిర్ధారించాలి.",
           "hi-IN": "मैंने आपका अनुरोध हमारी टीम के लिए दर्ज किया है। अगले कदम की पुष्टि टीम करेगी।"}
OPT_OUT = {"en-IN": "I’ve recorded that you do not wish to receive further calls.",
           "te-IN": "మీకు ఇకపై కాల్ చేయవద్దని నమోదు చేశాను।",
           "hi-IN": "मैंने दर्ज कर दिया है कि आप आगे फ़ोन नहीं चाहते।"}
YES = {"yes", "yes please", "sure", "go ahead", "haan", "ha", "हाँ", "हां", "जी हाँ", "అవును", "సరే"}


@router.websocket("/media/{identifier}")
async def phone_media(ws: WebSocket, identifier: UUID):
    app, acquired, connected, engine = ws.app.state, False, False, None
    service = app.telephone
    monitor = None
    transport = None
    outcome_state, failure = "completed", None
    close_code, close_note = 1000, "Telephone session completed."
    safe_metrics = {"citations": []}
    interrupt_events = []
    count = 0
    willing = False
    origins = ws.headers.getlist("origin")
    if service.config.disabled or len(origins) != 1 or origins[0] not in app.settings.allowed_origins:
        await ws.close(code=1008)
        return
    try:
        async with asyncio.timeout(4), app.sessions() as db:
            actor = await current_principal(ws, db)
            call = await row(db, TelephoneCall, actor.organization_id, identifier)
            if not call or actor.role != "admin" or call.status != "answered":
                raise HTTPException(403)
            agent = await row(db, Agent, actor.organization_id, call.agent_id)
            session = await row(db, CallSession, actor.organization_id, call.session_id)
    except (HTTPException, TimeoutError):
        await ws.close(code=1008)
        return
    org, key = actor.organization_id, f"{service.queue.base}:media:{identifier}"
    holder = uuid4().hex
    try:
        acquired = await app.redis.set(key, holder, nx=True, ex=service.config.call_seconds + 20)
        if not acquired:
            await ws.close(code=1008)
            return
        await ws.accept()
        async with asyncio.timeout(5):
            stream = stream_start(unpack_message(await ws.receive()), session.provider_call_id)
        async with app.sessions() as db:
            await set_tenant(db, org)
            current = await row(db, TelephoneCall, org, identifier, lock=True)
            if current.status != "answered" or current.expires_at <= now():
                raise SessionExit("Telephone call is no longer available", 1008)
            await service.apply(db, current, "connected", "media:connected")
            await service.apply(db, current, "in_progress", "media:conversation")
            await db.commit()
        connected = True

        async def gather(event_data):
            nonlocal count
            kind = event_data["type"]
            if kind == "knowledge":
                safe_metrics["citations"] = (safe_metrics["citations"] + event_data["citations"])[-10:]
            if kind == "usage":
                safe_metrics.update(event_data["usage"])
            if kind == "interrupt":
                interrupt_events.append((event_data["generation"], now()))
            if kind != "transcript" or not service.config.retain_transcripts:
                return
            async with asyncio.timeout(1), app.sessions() as db:
                await set_tenant(db, org)
                if count < 150:
                    count += 1
                    db.add(TranscriptTurn(organization_id=org, session_id=session.id, sequence=count,
                        speaker="agent" if event_data["role"] == "assistant" else "customer",
                        language=event_data["language"], content=event_data["text"][:1200]))
                await db.commit()

        profile = agent_configuration(agent)

        async def knowledge(query, language, context_id):
            async with asyncio.timeout(1.25), app.sessions() as db:
                await set_tenant(db, org)
                result = await retrieve(db, org, actor.user_id, query, language, context_id=context_id,
                                        project_id=agent.project_id,
                                        encoder=app.knowledge_encoder)
                await db.commit()
                return result

        async def handler(query, language):
            nonlocal willing
            words = normalize(query).strip(" .?!।")
            if search(r"\b(?:do not call|don't call|stop calling|remove my number)\b|ఫోన్ చేయవద్దు|कॉल मत करना|फ़ोन मत करना", words):
                kind, reply, close = "do_not_contact", OPT_OUT, True
            elif not willing:
                if words not in YES:
                    return (END[language], True) if words in {"no", "no thanks", "नहीं", "వద్దు"} else (GREET[language], False)
                willing = True
                async with app.sessions() as db:
                    await set_tenant(db, org)
                    await event(db, call, "customer_willing", "customer:willing")
                    await db.commit()
                return CONTINUE[language], False
            elif search(r"\b(?:call me back|please call back|request a callback)\b|తిరిగి కాల్ చేయండి|वापस फ़ोन करें", words):
                kind, reply, close = "callback_requested", PENDING, False
            elif search(r"\b(?:i want|i would like|i'd like|please arrange) (?:to book )?a site visit\b|సైట్ విజిట్ కావాలి|साइट विजिट चाहिए", words):
                kind, reply, close = "site_visit_requested", PENDING, False
            elif search(r"\b(?:speak to a person|talk to a human|transfer me)\b|మానవ సహాయం కావాలి|किसी व्यक्ति से बात", words):
                kind, reply, close = "human_assistance_requested", PENDING, False
            else:
                return None
            if kind != "do_not_contact" and kind not in profile.actions:
                return None
            async with app.sessions() as db:
                await set_tenant(db, org)
                today = await row(db, TelephoneCall, org, identifier, lock=True)
                if today.status in TERMINAL:
                    return END[language], True
                await outcome(db, today, kind, True)
                await audit(db, org, actor.user_id, "telephone_customer_confirmation", today.id)
                await db.commit()
            return reply[language], close

        config = apply_voice_policy(app.phone_voice, profile) if agent.configuration else app.phone_voice
        transport = TelephoneTransport(ws, stream, config.input_rate, config.output_rate, is_simulated=True, observe=gather)
        preferred = agent.language if call.language == "auto" else call.language
        engine = VoiceSession(transport, config, app.phone_voice_providers,
                              Start(type="start", voice=next(iter(config.voices)), language=call.language),
                              knowledge, telephone_handler=handler, greeting_text=GREET[preferred], input_queue_wait=.25,
                              agent_profile=profile if agent.configuration else None)
        engine.dialogue.language = preferred

        async def watch():
            failures = 0
            await asyncio.sleep(2 + (identifier.int % 31) / 10)
            while True:
                authorized = False
                try:
                    async with asyncio.timeout(5), app.sessions() as db:
                        latest = await current_principal(ws, db)
                        current = await row(db, TelephoneCall, org, identifier)
                        if latest == actor and current and current.status not in TERMINAL and current.expires_at > now():
                            authorized = True
                            failures = 0
                            # Persist checkpoints independently from the playback critical path.
                            if safe_metrics and current.metrics != safe_metrics:
                                fresh = await row(db, TelephoneCall, org, identifier, lock=True)
                                await db.refresh(fresh)
                                if fresh.status not in TERMINAL:
                                    fresh.metrics = dict(safe_metrics)
                                    await db.commit()
                except (TimeoutError, RedisError, SQLAlchemyError):
                    authorized = False
                    failures += 1
                    if failures < 2:
                        await asyncio.sleep(1)
                        continue
                except HTTPException:
                    pass
                if authorized:
                    await asyncio.sleep(6)
                    continue
                engine.finish("Telephone session has ended.")
                return

        monitor = asyncio.create_task(watch())
        await engine.run()
    except SessionExit as problem:
        outcome_state, failure = ("completed", None) if problem.code == 1000 else ("failed", "media_rejected")
        close_code, close_note = problem.code, problem.reason
    except WebSocketDisconnect:
        outcome_state, failure = "failed", "media_disconnected"
        close_code, close_note = 1011, "Telephone media disconnected."
    except asyncio.CancelledError:
        outcome_state, failure = "failed", "worker_shutdown"
        raise
    except Exception:
        outcome_state, failure = "failed", "media_session_error"
        close_code, close_note = 1011, "Telephone media could not continue."
    finally:
        with CancelScope(shield=True):
            if monitor:
                monitor.cancel()
                await asyncio.gather(monitor, return_exceptions=True)
            if connected:
                with suppress(Exception):
                    async with asyncio.timeout(3), app.sessions() as db:
                        await set_tenant(db, org)
                        active = await row(db, TelephoneCall, org, identifier, lock=True)
                        if engine:
                            safe_metrics.update(engine.usage.snapshot())
                        if transport:
                            safe_metrics.update(interruptions=len(transport.interruption_ms),
                                response_ms=[round(value, 2) for value in transport.response_ms],
                                interruption_ms=[round(value, 2) for value in transport.interruption_ms],
                                decode_ms=[round(value, 4) for value in transport.decode_ms[:500]])
                        if active.status not in TERMINAL:
                            await service.apply(db, active, outcome_state, "media:final", metrics=safe_metrics, reason=failure)
                        for generation, occurred_at in interrupt_events:
                            await event(db, active, "interrupted", f"interrupt:{generation}", occurred_at=occurred_at)
                        await db.commit()
                        await service.publish(active)
            if acquired:
                with suppress(Exception):
                    async with asyncio.timeout(2):
                        await app.redis.eval(UNLOCK, 1, key, holder)
                with suppress(Exception):
                    await ws.send_json({"event": "voice", "data": {"type": "closed", "message": close_note}})
                    await ws.close(code=close_code if connected else 1008)
