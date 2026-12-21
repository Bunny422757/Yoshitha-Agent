from datetime import datetime, timezone

from sqlalchemy import delete, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.knowledge.models import KnowledgeChunk, KnowledgeReview, KnowledgeSource, PropertyFact
from app.knowledge.text import digest, safe_excerpt, split_sections, terms
from app.models import KnowledgeDocument


STATES = {"draft", "pending_review", "approved", "rejected", "archived"}
TRANSITIONS = {"draft": {"pending_review", "archived"}, "pending_review": {"approved", "rejected", "archived"},
               "approved": {"archived"}, "rejected": {"draft", "archived"}, "archived": set()}
FACT_KINDS = {"price", "availability", "dimensions", "payments", "offer", "project_status", "appointment", "approval"}
MAX_CHUNKS = 400


def now():
    return datetime.now(timezone.utc)


async def review_event(db, org, actor, entity, entity_id, action, reason=""):
    await db.execute(insert(KnowledgeReview).inline().values(organization_id=org, actor_id=actor, entity=entity,
                                                            entity_id=entity_id, action=action, reason=reason[:300]))


async def scoped(db, model, org, identifier, lock=False):
    query = select(model).where(model.organization_id == org, model.id == identifier)
    return await db.scalar(query.with_for_update() if lock else query)


async def get_source(db, org, kind, locator, label):
    query = pg_insert(KnowledgeSource).values(organization_id=org, kind=kind, locator=locator, label=label,
                                             last_seen_at=now())
    query = query.on_conflict_do_update(index_elements=["organization_id", "kind", "locator"],
                                        set_={"last_seen_at": now()}).returning(KnowledgeSource.id)
    return await db.scalar(query)


async def add_version(db, org, source_id, title, body, content_hash, processing, *, project_id=None, note=None, attributes=None):
    source = await scoped(db, KnowledgeSource, org, source_id, lock=True)
    if not source:
        raise ValueError("Source was not found")
    items = (await db.scalars(select(KnowledgeDocument).where(KnowledgeDocument.organization_id == org,
                         KnowledgeDocument.source_id == source_id).order_by(KnowledgeDocument.version.desc()))).all()
    existing = next((item for item in items if item.content_hash == content_hash), None)
    if existing:
        return existing, False
    doc = KnowledgeDocument(organization_id=org, source_id=source_id, project_id=project_id,
                            title=title[:200], source_reference=source.locator, content=body,
                            content_hash=content_hash, processing=processing, version=items[0].version + 1 if items else 1,
                            error_note=note, extracted=attributes or {}, status="draft")
    db.add(doc)
    await db.flush()
    return doc, True


async def index_document(db, org, doc, encoder):
    if doc.processing != "ready":
        return 0
    parts = list(split_sections(doc.content, doc.title, doc.extracted.get("default_topic")))
    unique = {}
    for heading, topic, excerpt in parts:
        key = digest(f"{heading}\n{excerpt}")
        unique.setdefault(key, (heading, topic, excerpt))
    if len(unique) > MAX_CHUNKS:
        raise ValueError("Document would produce too many knowledge chunks")
    known = {}
    if encoder:
        pairs = await db.execute(select(KnowledgeChunk.content_hash, KnowledgeChunk.embedding).where(
            KnowledgeChunk.organization_id == org, KnowledgeChunk.content_hash.in_(list(unique)),
            KnowledgeChunk.embedding_model == encoder.identity,
        ))
        for key, embedding in pairs:
            known[key] = embedding
        missing = {key: f"{heading}\n{excerpt}" for key, (heading, _, excerpt) in unique.items() if key not in known}
        known.update(zip(missing, await encoder.embed(list(missing.values())), strict=True))
    await db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.organization_id == org, KnowledgeChunk.document_id == doc.id))
    db.add_all(KnowledgeChunk(organization_id=org, document_id=doc.id, position=position, heading=heading,
                              topic=topic, excerpt=excerpt, terms=terms(heading + " " + excerpt, topic), content_hash=key,
                              customer_safe=safe_excerpt(excerpt, topic), embedding_model=encoder.identity if encoder else None,
                              embedding=known.get(key))
               for position, (key, (heading, topic, excerpt)) in enumerate(unique.items()))
    return len(unique)


async def transition_document(db, org, actor, doc, target, reason):
    if target not in TRANSITIONS[doc.status]:
        raise ValueError("Invalid review transition")
    if target == "approved":
        if doc.processing != "ready" or not doc.content.strip() or not doc.source_id:
            raise ValueError("An extracted, indexed document is required")
        count = await db.scalar(select(KnowledgeChunk.id).where(KnowledgeChunk.organization_id == org,
                                                              KnowledgeChunk.document_id == doc.id).limit(1))
        if not count:
            raise ValueError("Index the document before approval")
        rows = (await db.scalars(select(KnowledgeDocument).where(KnowledgeDocument.organization_id == org,
                KnowledgeDocument.source_id == doc.source_id, KnowledgeDocument.status == "approved",
                KnowledgeDocument.id != doc.id))).all()
        if any(item.version > doc.version for item in rows):
            raise ValueError("A newer approved version already exists")
        for item in rows:
            item.status = "archived"
            await review_event(db, org, actor, "document", item.id, "archived", "Superseded by a reviewed version")
        doc.verified_at = now()
    doc.status = target
    await review_event(db, org, actor, "document", doc.id, target, reason)


async def clear_document(db, org, actor, doc):
    await db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.organization_id == org, KnowledgeChunk.document_id == doc.id))
    await db.execute(update(PropertyFact).where(PropertyFact.organization_id == org, PropertyFact.document_id == doc.id)
                     .values(status="archived"))
    doc.content = ""
    doc.extracted = {}
    doc.content_hash = None
    doc.embedding = None
    doc.embedding_model = None
    doc.status, doc.processing = "archived", "deleted"
    await review_event(db, org, actor, "document", doc.id, "deleted")
