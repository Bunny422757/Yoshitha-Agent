import asyncio
import re
from typing import Literal
from urllib.parse import unquote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.orm import load_only

from app.database import set_tenant
from app.knowledge.documents import MAX_TEXT, MAX_UPLOAD, DocumentError, extract_isolated, safe_name
from app.knowledge.models import KnowledgeChunk, KnowledgeReview, KnowledgeSource, ProjectKnowledge, PropertyFact
from app.knowledge.retrieval import project_inventory, retrieve
from app.knowledge.store import (FACT_KINDS, STATES, TRANSITIONS, add_version, clear_document, get_source,
                                 index_document, now, review_event, scoped, transition_document)
from app.knowledge.text import clean, digest, normalize, safe_fact_value
from app.knowledge.website import CrawlError, Fetcher, crawl, website_client
from app.models import KnowledgeDocument, RealEstateProject
from app.security import Admin, DB, require_origin

router = APIRouter(prefix="/api/v1/knowledge", tags=["knowledge"])
write = [Depends(require_origin)]


class Review(BaseModel):
    status: Literal["draft", "pending_review", "approved", "rejected", "archived"]
    reason: str = Field(default="", max_length=300)


class Search(BaseModel):
    query: str = Field(min_length=1, max_length=800)
    language: Literal["en-IN", "te-IN", "hi-IN"] = "en-IN"
    method: Literal["lexical", "semantic", "hybrid"] = "hybrid"
    preview: bool = False
    project_id: UUID | None = None
    context_id: UUID | None = None


class Edit(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=MAX_TEXT)
    project_id: UUID | None = None


class ProjectInput(BaseModel):
    id: UUID | None = None
    document_id: UUID
    name: str = Field(min_length=2, max_length=150)
    region: str = Field(min_length=2, max_length=100)
    aliases: list[str] = Field(default_factory=list, max_length=16)
    category: str = Field(default="", max_length=120)


class FactInput(BaseModel):
    project_id: UUID
    document_id: UUID
    kind: str
    value: str = Field(min_length=1, max_length=300)
    valid_from: AwareDatetime
    valid_until: AwareDatetime


class SourceUpdate(BaseModel):
    active: bool


def fields(item, names):
    return {name: getattr(item, name) for name in names.split()}


def document(item):
    return fields(item, "id source_id title project_id version content_hash status processing error_note retrieved_at verified_at source_reference")


async def need(db, model, org, identifier, lock=False):
    item = await scoped(db, model, org, identifier, lock)
    if item is None:
        raise HTTPException(404, "Record not found")
    return item


async def locked_doc(db, org, identifier):
    doc = await need(db, KnowledgeDocument, org, identifier)
    if doc.source_id:
        await need(db, KnowledgeSource, org, doc.source_id, True)
    # Refresh after waiting on the source lock to observe any concurrent review.
    await db.refresh(doc, with_for_update=True)
    return doc


async def rate(request, actor, action, maximum):
    redis = request.app.state.redis
    key = f"{request.app.state.settings.redis_namespace}:knowledge:{action}:{actor.user_id}"
    async with redis.pipeline(transaction=True) as commands:
        commands.incr(key).expire(key, 60, nx=True)
        count, _ = await commands.execute()
    if count > maximum:
        raise HTTPException(429, "Knowledge request limit reached. Try again shortly.", {"Retry-After": "60"})


async def save_index(request, db, org, doc):
    if doc.processing != "ready":
        return 0
    try:
        return await index_document(db, org, doc, request.app.state.knowledge_encoder)
    except ValueError as error:
        raise HTTPException(422, "The document exceeds indexing limits") from error


@router.get("/overview")
async def overview(request: Request, db: DB, actor: Admin):
    org = actor.organization_id
    states = dict((await db.execute(select(KnowledgeDocument.status, func.count()).where(
        KnowledgeDocument.organization_id == org).group_by(KnowledgeDocument.status))).all())
    indexed, embedded = (await db.execute(select(func.count(), func.count(KnowledgeChunk.embedding)).where(
        KnowledgeChunk.organization_id == org))).one()
    last = await db.scalar(select(func.max(KnowledgeDocument.verified_at)).where(
        KnowledgeDocument.organization_id == org, KnowledgeDocument.status == "approved"))
    count = await db.scalar(select(func.count()).select_from(KnowledgeSource).where(KnowledgeSource.organization_id == org))
    return {"states": states, "chunks": indexed, "embedded_chunks": embedded, "sources": count, "latest_review": last,
            "embedding": request.app.state.knowledge_encoder.identity if request.app.state.knowledge_encoder else None}


@router.get("/sources")
async def sources(db: DB, actor: Admin):
    items = (await db.scalars(select(KnowledgeSource).where(KnowledgeSource.organization_id == actor.organization_id)
                              .order_by(KnowledgeSource.last_seen_at.desc()).limit(150))).all()
    return [fields(item, "id kind locator label active last_seen_at") for item in items]


@router.post("/sources/{identifier}", dependencies=write)
async def source_update(identifier: UUID, data: SourceUpdate, db: DB, actor: Admin):
    src = await need(db, KnowledgeSource, actor.organization_id, identifier, True)
    src.active = data.active
    await review_event(db, actor.organization_id, actor.user_id, "source", src.id, "activated" if src.active else "disabled")
    await db.commit()
    return fields(src, "id active")


@router.get("/documents")
async def documents(db: DB, actor: Admin, status: str = "", q: str = Query("", max_length=150),
                    offset: int = Query(0, ge=0), source_id: UUID | None = None):
    doc = KnowledgeDocument
    stmt = select(doc).where(doc.organization_id == actor.organization_id).options(
        load_only(doc.id, doc.source_id, doc.title, doc.project_id, doc.version, doc.content_hash, doc.status,
                  doc.processing, doc.error_note, doc.retrieved_at, doc.verified_at, doc.source_reference))
    if status:
        if status not in STATES:
            raise HTTPException(422, "Unknown document state")
        stmt = stmt.where(KnowledgeDocument.status == status)
    if q:
        stmt = stmt.where(KnowledgeDocument.title.icontains(q, autoescape=True))
    if source_id:
        stmt = stmt.where(KnowledgeDocument.source_id == source_id)
    rows = (await db.scalars(stmt.order_by(KnowledgeDocument.retrieved_at.desc(), KnowledgeDocument.id)
                             .offset(offset).limit(75))).all()
    return [document(doc) for doc in rows]


@router.get("/documents/{identifier}")
async def document_detail(identifier: UUID, db: DB, actor: Admin):
    doc = await need(db, KnowledgeDocument, actor.organization_id, identifier)
    reviews = (await db.scalars(select(KnowledgeReview).where(KnowledgeReview.organization_id == actor.organization_id,
        KnowledgeReview.entity == "document", KnowledgeReview.entity_id == identifier)
        .order_by(KnowledgeReview.created_at.desc()).limit(80))).all()
    return document(doc) | {"content": doc.content, "extracted": doc.extracted,
                            "reviews": [fields(item, "action reason actor_id created_at") for item in reviews]}


@router.post("/documents/upload", dependencies=write)
async def upload(request: Request, db: DB, actor: Admin, title: str = Query("", max_length=200),
                 project_id: UUID | None = None):
    await rate(request, actor, "upload", 6)
    if request.headers.get("content-type") != "application/octet-stream":
        raise HTTPException(415, "Send a supported document as a binary file")
    try:
        name, extension = safe_name(unquote(request.headers.get("x-document-name", "")))
    except DocumentError as error:
        raise HTTPException(422, str(error)) from None
    await db.rollback()
    async with request.app.state.knowledge_parser_slots:
        raw = bytearray()
        try:
            async with asyncio.timeout(20):
                async for block in request.stream():
                    if len(raw) + len(block) > MAX_UPLOAD:
                        raise HTTPException(413, "Document exceeds 8 MiB")
                    raw.extend(block)
        except TimeoutError:
            raise HTTPException(408, "Upload timed out") from None
        if not raw:
            raise HTTPException(422, "Document is empty")
        key = digest(bytes(raw))
        note = None
        try:
            body, state = await asyncio.to_thread(extract_isolated, bytes(raw), extension)
            if state == "needs_ocr":
                note = "Text coverage is too low. Upload a reviewed text version."
        except DocumentError as error:
            body, state, note = "", "failed", str(error)
    # Keep logical version histories by filename; reject byte-identical duplicate uploads.
    org = actor.organization_id
    await set_tenant(db, org)
    if project_id:
        await need(db, RealEstateProject, org, project_id)
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:org, 0))"), {"org": str(org)})
    duplicate = await db.scalar(select(KnowledgeDocument).join(KnowledgeSource, (KnowledgeSource.id == KnowledgeDocument.source_id) &
            (KnowledgeSource.organization_id == KnowledgeDocument.organization_id)).where(
            KnowledgeDocument.organization_id == org, KnowledgeDocument.content_hash == key, KnowledgeSource.kind == "upload").limit(1))
    if duplicate:
        return {"document": document(duplicate), "created": False}
    source = await get_source(db, org, "upload", name.casefold(), name)
    doc, created = await add_version(db, org, source, clean(title) or name, body, key, state, project_id=project_id, note=note)
    if created:
        await save_index(request, db, org, doc)
        await review_event(db, org, actor.user_id, "document", doc.id, "uploaded")
    await db.commit()
    return {"document": document(doc), "created": created}


@router.post("/documents/{identifier}/edit", dependencies=write)
async def edit_document(identifier: UUID, data: Edit, request: Request, db: DB, actor: Admin):
    org = actor.organization_id
    await rate(request, actor, "index", 6)
    prior = await locked_doc(db, org, identifier)
    body, title = clean(data.content), clean(data.title)
    if not body or not title or not prior.source_id or prior.processing == "deleted":
        raise HTTPException(422, "A source, title and usable text are required")
    if data.project_id:
        await need(db, RealEstateProject, org, data.project_id)
    key = digest(f"{title}\n{data.project_id}\n{body}")
    doc, created = await add_version(db, org, prior.source_id, title, body, key, "ready", project_id=data.project_id)
    if created:
        await save_index(request, db, org, doc)
        await review_event(db, org, actor.user_id, "document", doc.id, "corrected")
    await db.commit()
    return {"document": document(doc), "created": created}


@router.post("/documents/{identifier}/review", dependencies=write)
async def document_review(identifier: UUID, data: Review, db: DB, actor: Admin):
    org = actor.organization_id
    item = await locked_doc(db, org, identifier)
    if data.status == "approved" and item.source_id:
        source = await need(db, KnowledgeSource, org, item.source_id)
        if not source.active:
            raise HTTPException(409, "Activate the source before approval")
    try:
        await transition_document(db, org, actor.user_id, item, data.status, clean(data.reason))
    except ValueError as error:
        raise HTTPException(409, str(error)) from None
    await db.commit()
    return document(item)


@router.post("/documents/{identifier}/reindex", dependencies=write)
async def reindex(identifier: UUID, request: Request, db: DB, actor: Admin):
    await rate(request, actor, "index", 6)
    item = await locked_doc(db, actor.organization_id, identifier)
    if item.processing != "ready":
        raise HTTPException(409, "Only documents with extracted text can be indexed")
    count = await save_index(request, db, actor.organization_id, item)
    await review_event(db, actor.organization_id, actor.user_id, "document", item.id, "reindexed")
    await db.commit()
    return {"chunks": count}


@router.post("/documents/{identifier}/delete", dependencies=write)
async def delete_document(identifier: UUID, db: DB, actor: Admin):
    item = await locked_doc(db, actor.organization_id, identifier)
    if item.processing != "deleted":
        await clear_document(db, actor.organization_id, actor.user_id, item)
        await db.commit()
    return {"status": "deleted"}


@router.get("/projects")
async def projects(db: DB, actor: Admin):
    return await project_inventory(db, actor.organization_id, True)


@router.post("/projects", dependencies=write)
async def project_save(data: ProjectInput, db: DB, actor: Admin):
    org = actor.organization_id
    doc = await locked_doc(db, org, data.document_id)
    name, region = clean(data.name), clean(data.region)
    aliases = list(dict.fromkeys(clean(value) for value in data.aliases))
    if not name or not region or any(not 2 <= len(value) <= 150 for value in aliases):
        raise HTTPException(422, "Provide a project name, region and valid aliases")
    if doc.status != "approved" or doc.project_id not in {None, data.id}:
        raise HTTPException(409, "Select an approved document for this project")
    if data.id is None:
        item = RealEstateProject(organization_id=org, name=name, region=region, source_reference=doc.source_reference,
                                 verified_at=now())
        db.add(item)
        await db.flush()
    else:
        item = await need(db, RealEstateProject, org, data.id, True)
        item.name, item.region, item.source_reference, item.verified_at = name, region, doc.source_reference, now()
    doc.project_id = item.id
    record = await db.scalar(select(ProjectKnowledge).where(ProjectKnowledge.organization_id == org,
                                                           ProjectKnowledge.project_id == item.id).with_for_update())
    if record is None:
        record = ProjectKnowledge(organization_id=org, project_id=item.id)
        db.add(record)
    record.document_id, record.aliases = doc.id, aliases
    record.attributes = {"category": clean(data.category), "location": region}
    await review_event(db, org, actor.user_id, "project", item.id, "verified")
    await db.commit()
    return {"id": item.id, "name": item.name}


@router.get("/facts")
async def facts(db: DB, actor: Admin):
    items = (await db.scalars(select(PropertyFact).where(PropertyFact.organization_id == actor.organization_id)
                              .order_by(PropertyFact.created_at.desc()).limit(250))).all()
    return [fields(item, "id project_id document_id kind value status valid_from valid_until verified_at") for item in items]


@router.post("/facts", dependencies=write)
async def create_fact(data: FactInput, db: DB, actor: Admin):
    org = actor.organization_id
    value = clean(data.value)
    if data.kind not in FACT_KINDS or not value or data.valid_until <= data.valid_from:
        raise HTTPException(422, "A fact kind, value and increasing validity window are required")
    await need(db, RealEstateProject, org, data.project_id)
    doc = await locked_doc(db, org, data.document_id)
    if doc.project_id != data.project_id or doc.status != "approved":
        raise HTTPException(409, "Select approved evidence linked to the project")
    evidence = normalize(clean(doc.content))
    literal = re.escape(normalize(value))
    if not safe_fact_value(value) or not re.search(rf"(?<![\w.,]){literal}(?!\w|[.,]\d)", evidence):
        raise HTTPException(422, "The fact value must appear verbatim in approved evidence")
    item = PropertyFact(organization_id=org, project_id=data.project_id, document_id=doc.id, kind=data.kind,
                        value=value, valid_from=data.valid_from, valid_until=data.valid_until, status="draft")
    db.add(item)
    await db.flush()
    await review_event(db, org, actor.user_id, "fact", item.id, "created")
    await db.commit()
    return {"id": item.id, "status": item.status}


@router.post("/facts/{identifier}/review", dependencies=write)
async def fact_review(identifier: UUID, data: Review, db: DB, actor: Admin):
    org = actor.organization_id
    item = await need(db, PropertyFact, org, identifier)
    doc = await locked_doc(db, org, item.document_id)
    await db.refresh(item, with_for_update=True)
    if data.status not in TRANSITIONS[item.status]:
        raise HTTPException(409, "Invalid review transition")
    if data.status == "approved":
        src = await need(db, KnowledgeSource, org, doc.source_id) if doc.source_id else None
        if item.valid_until <= now() or doc.status != "approved" or doc.project_id != item.project_id or not src or not src.active:
            raise HTTPException(409, "Current validity and active, approved project evidence are required")
        item.verified_at = now()
    item.status = data.status
    await review_event(db, org, actor.user_id, "fact", item.id, item.status, clean(data.reason))
    await db.commit()
    return {"id": item.id, "status": item.status}


@router.post("/search", dependencies=write)
async def search(data: Search, request: Request, db: DB, actor: Admin):
    await rate(request, actor, "search", 40)
    query = clean(data.query)
    if not query:
        raise HTTPException(422, "Enter a search query")
    encoder = request.app.state.knowledge_encoder
    if data.method == "semantic" and encoder is None:
        raise HTTPException(409, "Install a local embedding model and restart to use semantic search")
    result = await retrieve(db, actor.organization_id, actor.user_id, query, data.language,
                            project_id=data.project_id, context_id=data.context_id, preview=data.preview,
                            method=data.method, encoder=encoder)
    await db.commit()
    return result


@router.post("/website/run", dependencies=write)
async def website(request: Request, db: DB, actor: Admin, dry_run: bool = True, limit: int = Query(25, ge=1, le=45)):
    await rate(request, actor, "website", 3)
    lock = request.app.state.knowledge_crawl_lock
    if lock.locked():
        raise HTTPException(409, "A website scan is already running")
    await db.rollback()
    try:
        async with lock, asyncio.timeout(95), website_client() as client:
            pages, summary = await crawl(Fetcher(client), limit=limit)
    except (CrawlError, TimeoutError) as error:
        raise HTTPException(502, str(error) or "Website scan exceeded its time limit") from None
    inventory = [{"url": page.url, "title": page.title, "project": page.project, "hash": page.content_hash,
                  "processing": page.processing} for page in pages]
    summary.update({"dry_run": dry_run, "documents": inventory, "created": 0, "chunks": 0})
    if not dry_run:
        org = actor.organization_id
        await set_tenant(db, org)
        for page in pages:
            source_id = await get_source(db, org, "website", page.url, page.title)
            doc, created = await add_version(db, org, source_id, page.title, page.content, page.content_hash, page.processing,
                                             attributes=page.metadata, note=None if page.processing == "ready" else "Text extraction needs review")
            if created:
                summary["chunks"] += await save_index(request, db, org, doc)
                summary["created"] += 1
                await review_event(db, org, actor.user_id, "document", doc.id, "ingested")
        await db.commit()
    return summary
