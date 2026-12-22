from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool

from app.agent_configuration import AgentConfiguration, agent_configuration, providers_catalog
from app.database import set_tenant
from app.models import Agent, Appointment, CallSession, Contact, Organization, RealEstateProject, User
from app.providers import Language
from app.security import (
    COOKIE, PASSWORD_HASHER, Admin, CurrentUser, DB, audit, check_login_limit, create_session,
    require_origin, revoke_session, unauthorized, verify_password,
)

router = APIRouter(prefix="/api/v1")
ORIGIN = [Depends(require_origin)]
Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{1,62}$")]
AgentName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100,
                                              pattern=r"^[^\x00-\x1f\x7f]+$")]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Input):
    organization: Slug
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class Account(BaseModel):
    organization: str
    role: str


class AgentInput(Input):
    name: AgentName
    language: Language = "te-IN"


class AgentView(AgentInput):
    model_config = ConfigDict(from_attributes=True)
    id: UUID


class AgentUpdate(AgentInput):
    configuration: AgentConfiguration
    active: bool
    project_id: UUID | None = None


class Dashboard(BaseModel):
    agents: int
    contacts: int
    call_sessions: int
    appointments: int
    recent_agents: list[AgentView]
    providers: dict[str, str]
    live_calling_enabled: bool


@router.post("/auth/login", response_model=Account, dependencies=ORIGIN)
async def login(payload: Login, request: Request, response: Response, db: DB):
    email = payload.email.lower()
    await check_login_limit(request, payload.organization, email)
    organization = await db.scalar(select(Organization).where(Organization.slug == payload.organization))
    user = None
    if organization:
        await set_tenant(db, organization.id)
        user = await db.scalar(select(User).where(
            User.organization_id == organization.id, User.email == email, User.active.is_(True),
        ))
    encoded = user.password_hash if user else request.app.state.dummy_hash
    async with request.app.state.password_slots:
        valid = await run_in_threadpool(verify_password, encoded, payload.password)
        if not valid or user is None or organization is None:
            raise unauthorized()
        if PASSWORD_HASHER.check_needs_rehash(encoded):
            user.password_hash = await run_in_threadpool(PASSWORD_HASHER.hash, payload.password)
    await audit(db, user.organization_id, user.id, "auth.login")
    await db.commit()
    await revoke_session(request)
    token = await create_session(request, user)
    settings = request.app.state.settings
    response.set_cookie(COOKIE, token, max_age=settings.session_seconds, secure=settings.secure_cookie,
                        httponly=True, samesite="strict", path="/api")
    return Account(organization=organization.name, role=user.role)


@router.post("/auth/logout", status_code=204, dependencies=ORIGIN)
async def logout(request: Request, response: Response):
    await revoke_session(request)
    response.delete_cookie(COOKIE, path="/api", secure=request.app.state.settings.secure_cookie,
                           httponly=True, samesite="strict")


@router.get("/auth/me", response_model=Account)
async def me(principal: CurrentUser):
    return Account(organization=principal.organization_name, role=principal.role)


@router.get("/dashboard", response_model=Dashboard)
async def dashboard(request: Request, principal: CurrentUser, db: DB):
    org = principal.organization_id
    models = {"agents": Agent, "contacts": Contact, "call_sessions": CallSession, "appointments": Appointment}
    counts = await db.execute(select(*[
        select(func.count()).select_from(model).where(model.organization_id == org).scalar_subquery().label(key)
        for key, model in models.items()
    ]))
    recent = (await db.scalars(select(Agent).where(Agent.organization_id == org)
                              .order_by(Agent.created_at.desc(), Agent.id.desc()).limit(5))).all()
    settings = request.app.state.settings
    voice_config = request.app.state.voice_settings
    voice_mode = voice_config.mode
    return Dashboard(**counts.mappings().one(), recent_agents=[AgentView.model_validate(agent) for agent in recent],
                     providers={"stt": voice_mode, "tts": voice_mode,
                                "llm": "mock" if voice_config.selected_llm == "mock" else "live",
                                "telephony": settings.telephony_provider},
                     live_calling_enabled=settings.live_calling_enabled)


@router.get("/agents", response_model=list[AgentView])
async def agents(principal: CurrentUser, db: DB, offset: int = 0):
    if not 0 <= offset <= 1_000_000:
        raise HTTPException(422, "Offset must be between 0 and 1000000")
    return (await db.scalars(select(Agent).where(Agent.organization_id == principal.organization_id)
                             .order_by(Agent.created_at.desc(), Agent.id.desc()).offset(offset).limit(50))).all()


@router.get("/agents/{agent_id}", response_model=AgentView)
async def agent_details(agent_id: UUID, principal: CurrentUser, db: DB):
    agent = await db.scalar(select(Agent).where(Agent.id == agent_id,
                                               Agent.organization_id == principal.organization_id))
    if agent is None:
        raise HTTPException(404, "Agent not found")
    return agent


@router.get("/voice-providers")
async def voice_providers(request: Request, principal: CurrentUser):
    return providers_catalog(request.app.state.voice_settings)


@router.get("/agents/{agent_id}/configuration", response_model=AgentUpdate)
async def get_configuration(agent_id: UUID, principal: Admin, db: DB):
    agent = await agent_details(agent_id, principal, db)
    return AgentUpdate(name=agent.name, language=agent.language, active=agent.active,
                       project_id=agent.project_id, configuration=agent_configuration(agent))


@router.post("/agents/{agent_id}/configuration", response_model=AgentUpdate, dependencies=ORIGIN)
async def update_configuration(agent_id: UUID, payload: AgentUpdate, request: Request, principal: Admin, db: DB):
    agent = await agent_details(agent_id, principal, db)
    profile = payload.configuration
    if payload.language not in profile.supported_languages:
        raise HTTPException(422, "Primary language must be among supported languages")
    if payload.project_id and not await db.scalar(select(RealEstateProject.id).where(
        RealEstateProject.organization_id == principal.organization_id, RealEstateProject.id == payload.project_id
    )):
        raise HTTPException(404, "Project not found")
    if profile.voice and profile.voice not in request.app.state.voice_settings.voices:
        raise HTTPException(422, "Choose a voice from the current workspace catalogue")
    agent.name, agent.language, agent.active = payload.name, payload.language, payload.active
    agent.project_id, agent.configuration = payload.project_id, profile.model_dump(mode="json")
    await audit(db, principal.organization_id, principal.user_id, "agent.configure", agent.id)
    try:
        await db.commit()
    except IntegrityError as error:
        if getattr(getattr(error.orig, "diag", None), "constraint_name", None) != "uq_agents_org_name_ci":
            raise
        await db.rollback()
        raise HTTPException(409, "An agent with this name already exists") from None
    return payload


@router.post("/agents", response_model=AgentView, status_code=201, dependencies=ORIGIN)
async def create_agent(payload: AgentInput, principal: Admin, db: DB):
    agent = Agent(organization_id=principal.organization_id, **payload.model_dump())
    db.add(agent)
    try:
        await db.flush()
        await audit(db, principal.organization_id, principal.user_id, "agent.create", agent.id)
        await db.commit()
    except IntegrityError as error:
        if getattr(getattr(error.orig, "diag", None), "constraint_name", None) != "uq_agents_org_name_ci":
            raise
        await db.rollback()
        raise HTTPException(409, "An agent with this name already exists") from None
    return agent
