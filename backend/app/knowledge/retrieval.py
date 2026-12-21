from difflib import SequenceMatcher
from time import perf_counter

from sqlalchemy import and_, insert, or_, select
from sqlalchemy.orm import aliased, load_only

from app.knowledge.models import KnowledgeChunk, KnowledgeSource, ProjectKnowledge, PropertyFact, RetrievalAudit
from app.knowledge.store import now
from app.knowledge.text import COMMON, SENSITIVE, TOPIC_TERMS, bm25, classify, fuse, safe_excerpt, safe_fact_value, terms, words
from app.models import KnowledgeDocument, RealEstateProject

ABSTAIN = {
    "en-IN": "I don’t have confirmed information on that right now. Would you like help from the sales team?",
    "te-IN": "దీనిపై నిర్ధారిత సమాచారం నా దగ్గర లేదు. మా సేల్స్ టీమ్ సహాయం కావాలా?",
    "hi-IN": "मेरे पास अभी इसकी पुष्टि की हुई जानकारी नहीं है। क्या आप हमारी सेल्स टीम की सहायता चाहेंगे?",
}
CLARIFY = {"en-IN": "Which project do you mean?", "te-IN": "మీరు ఏ ప్రాజెక్ట్ గురించి అడుగుతున్నారు?",
           "hi-IN": "आप किस प्रोजेक्ट की बात कर रहे हैं?"}
ACCORDING = {"en-IN": "According to the verified records", "te-IN": "నిర్ధారించిన వివరాల ప్రకారం",
             "hi-IN": "पुष्टि किए गए रिकॉर्ड के अनुसार"}
COMMERCE_ABSTAIN = {
    "price": {"en-IN": "I don’t have confirmed information about the current price. Would you like help from the sales team?",
              "te-IN": "ప్రస్తుత ధర నాకు నిర్ధారణ కాలేదు. మా సేల్స్ టీమ్ సహాయం కావాలా?",
              "hi-IN": "अभी की कीमत की पुष्टि मेरे पास नहीं है। क्या हमारी सेल्स टीम आपकी मदद करे?"},
    "availability": {"en-IN": "I don’t have confirmed information about availability. Would you like help from the sales team?",
                     "te-IN": "ఏ ప్లాట్లు అందుబాటులో ఉన్నాయో నిర్ధారణ కాలేదు. మా సేల్స్ టీమ్ సహాయం కావాలా?",
                     "hi-IN": "कौन से प्लॉट उपलब्ध हैं, इसकी पुष्टि मेरे पास नहीं है। क्या हमारी सेल्स टीम आपकी मदद करे?"},
}
APPOINTMENT_NOTICE = {
    "en-IN": "Our team still needs to confirm a booking.",
    "te-IN": "బుకింగ్‌ను మా బృందం ఇంకా నిర్ధారించాలి.",
    "hi-IN": "बुकिंग की पुष्टि हमारी टीम करेगी।",
}


def match_projects(query: str, projects: list[dict]):
    tokens = words(query)
    flat = " " + " ".join(tokens) + " "
    exact = []
    for project in projects:
        aliases = [" ".join(words(a)) for a in (project["name"], *project["aliases"])]
        for alias in set(aliases):
            phrase = " " + alias + " "
            if alias and phrase in flat:
                start = flat.index(phrase)
                exact.append((start, start + len(phrase), project))
    if exact:
        # Keep the longest overlapping alias and preserve exact ties for clarification.
        return list({project["id"]: project for start, stop, project in sorted(exact, key=lambda m: m[0])
                     if not any(a <= start and b >= stop and b - a > stop - start for a, b, _ in exact)}.values())
    ranked = []
    for project in projects:
        score = 0.
        for alias in (project["name"], *project["aliases"]):
            base = words(alias)
            if len(base) < 2 or len(base) > len(tokens):
                continue
            expected = " ".join(base)
            for offset in range(len(tokens) - len(base) + 1):
                target = " ".join(tokens[offset:offset + len(base)])
                if len(target) >= 6:
                    score = max(score, SequenceMatcher(None, expected, target).ratio())
        if score >= .84:
            ranked.append((score, project))
    ranked.sort(key=lambda item: item[0], reverse=True)
    return [project for score, project in ranked[:3] if ranked[0][0] - score < .05]


def evidence_filter(doc, source, at):
    return and_(doc.status == "approved", doc.processing == "ready", doc.verified_at.is_not(None),
                doc.verified_at <= at, source.active.is_(True))


async def project_inventory(db, org, preview=False):
    statement = select(RealEstateProject, ProjectKnowledge).outerjoin(ProjectKnowledge, and_(
        ProjectKnowledge.organization_id == RealEstateProject.organization_id,
        ProjectKnowledge.project_id == RealEstateProject.id,
    )).where(RealEstateProject.organization_id == org).order_by(RealEstateProject.name).limit(500)
    if not preview:
        doc, source = aliased(KnowledgeDocument), aliased(KnowledgeSource)
        statement = statement.join(doc, and_(doc.id == ProjectKnowledge.document_id,
             doc.organization_id == ProjectKnowledge.organization_id)).join(source, and_(source.id == doc.source_id,
             source.organization_id == doc.organization_id)).where(RealEstateProject.verified_at.is_not(None),
                                                                    evidence_filter(doc, source, now()))
    rows = await db.execute(statement)
    return [{"id": p.id, "name": p.name, "region": p.region, "verified_at": p.verified_at,
             "document_id": details.document_id if details else None, "aliases": details.aliases if details else [],
             "metadata": {key: val for key, val in details.attributes.items() if preview or key in {"category", "location"}}
             if details else {}} for p, details in rows]


def cite(source, doc):
    return {"document_id": doc.id, "title": doc.title, "version": doc.version,
            "url": source.locator if source.kind == "website" else None, "verified_at": doc.verified_at}


async def verified_fact(db, org, project_id, topic, clock):
    rows = (await db.execute(select(PropertyFact, KnowledgeDocument, KnowledgeSource).join(KnowledgeDocument, and_(
        KnowledgeDocument.id == PropertyFact.document_id, KnowledgeDocument.organization_id == PropertyFact.organization_id
    )).join(KnowledgeSource, and_(KnowledgeSource.id == KnowledgeDocument.source_id,
                                KnowledgeSource.organization_id == KnowledgeDocument.organization_id)).where(
        PropertyFact.organization_id == org, PropertyFact.project_id == project_id, PropertyFact.kind == topic,
        PropertyFact.status == "approved", PropertyFact.verified_at.is_not(None), PropertyFact.verified_at <= clock,
        PropertyFact.valid_from <= clock, PropertyFact.valid_until > clock,
        KnowledgeDocument.project_id == project_id, evidence_filter(KnowledgeDocument, KnowledgeSource, clock),
    ).options(load_only(KnowledgeDocument.id, KnowledgeDocument.title, KnowledgeDocument.version, KnowledgeDocument.verified_at),
              load_only(KnowledgeSource.id, KnowledgeSource.kind, KnowledgeSource.locator))
      .order_by(PropertyFact.verified_at.desc(), PropertyFact.id).limit(31))).all()
    if not rows or len(rows) == 31 or len({" ".join(row[0].value.split()) for row in rows}) != 1:
        return None
    if not safe_fact_value(rows[0][0].value):
        return None
    return rows[0]


async def retrieve(db, org, actor, query, language="en-IN", *, project_id=None, context_id=None,
                   preview=False, method="hybrid", encoder=None):
    start = perf_counter()
    clock = now()
    topic = classify(query)
    inventory = await project_inventory(db, org, preview)
    matches = match_projects(query, inventory)
    explicitly_matched = bool(matches)
    if not matches and (project_id or context_id):
        matches = [item for item in inventory if item["id"] == (project_id or context_id)]
    primary = matches[0]["id"] if len(matches) == 1 else None
    result = {"answer": COMMERCE_ABSTAIN.get(topic, ABSTAIN)[language], "outcome": "abstain", "topic": topic, "method": method,
              "mode": "preview" if preview else "approved", "context_project_id": primary, "projects": matches,
              "citations": [], "hits": [], "semantic_available": encoder is not None}

    async def finish():
        result["latency_ms"] = max(0, round((perf_counter() - start) * 1000))
        await db.execute(insert(RetrievalAudit).inline().values(organization_id=org, actor_id=actor, project_id=primary,
                         preview=preview, outcome=result["outcome"], latency_ms=result["latency_ms"],
                         evidence_ids=[str(row["document_id"]) for row in result["citations"]]))
        return result

    if topic == "blocked":
        return await finish()
    tokens = set(words(query))
    comparison = bool(tokens & {"compare", "comparison", "versus", "vs", "బదులు", "పోల్చండి", "तुलना", "mukabla"})
    if (len(matches) > 1 and (not comparison or len(matches) != 2)) or (comparison and len(matches) != 2):
        result.update(outcome="clarify", answer=CLARIFY[language])
        return await finish()
    if project_id and (primary != project_id):
        return await finish()
    if topic in SENSITIVE and not preview:
        if matches:
            facts = [await verified_fact(db, org, item["id"], topic, clock) for item in matches]
            if all(facts):
                result["citations"] = [cite(row[2], row[1]) | {"fact_id": row[0].id, "valid_until": row[0].valid_until}
                                       for row in facts]
                result.update(outcome="grounded", answer=f"{ACCORDING[language]}. " + " ".join(
                    f"{item['name']}. {row[0].value}." for item, row in zip(matches, facts, strict=True)))
                if topic == "appointment":
                    result["answer"] += " " + APPOINTMENT_NOTICE[language]
        return await finish()
    if topic is None:
        aliases = {word for project in matches for alias in [project["name"], *project["aliases"]] for word in words(alias)}
        if not explicitly_matched or tokens - aliases - COMMON - {"details", "info", "information"}:
            if not explicitly_matched:
                result["outcome"] = "no_match"
            return await finish()
    topic = topic or "overview"
    result["topic"] = topic
    query_terms = terms(query, topic)
    chunk, doc, source = KnowledgeChunk, KnowledgeDocument, KnowledgeSource
    base = select(chunk, doc, source).join(doc, and_(doc.organization_id == chunk.organization_id, doc.id == chunk.document_id))\
        .join(source, and_(source.organization_id == doc.organization_id, source.id == doc.source_id))\
        .where(chunk.organization_id == org, doc.processing == "ready").options(
            load_only(chunk.id, chunk.heading, chunk.topic, chunk.excerpt, chunk.terms),
            load_only(doc.id, doc.title, doc.version, doc.verified_at, doc.project_id, doc.status),
            load_only(source.id, source.kind, source.locator))
    if preview:
        base = base.where(doc.status != "archived")
    else:
        base = base.where(chunk.customer_safe.is_(True), evidence_filter(doc, source, clock))
    if matches:
        base = base.where(doc.project_id.in_([item["id"] for item in matches]))
    elif topic == "location" and tokens - TOPIC_TERMS["location"] - COMMON:
        named = [item["id"] for item in inventory if set(words(item["region"])) & tokens]
        base = base.where(doc.project_id.in_(named)) if named else base.where(doc.project_id.is_(None))
    else:
        base = base.where(doc.project_id.is_(None))
    if not preview:
        base = base.where(chunk.topic == topic)
    lexical = {}
    details = {}
    if method != "semantic":
        rows = (await db.execute(base.where(chunk.terms.overlap(query_terms)).order_by(chunk.id).limit(600))).all()
        lexical = bm25(query_terms, {row[0].id: row[0].terms for row in rows})
        details = {row[0].id: row for row in rows}
    semantic = {}
    if method != "lexical" and encoder is not None:
        vector = (await encoder.embed([query], query=True))[0]
        distance = chunk.embedding.cosine_distance(vector).label("distance")
        rows = (await db.execute(base.add_columns(distance).where(chunk.embedding_model == encoder.identity,
                     chunk.embedding.is_not(None)).order_by(distance, chunk.id).limit(40))).all()
        semantic = {row[0].id: round(1 - row[3], 6) for row in rows if row[3] is not None}
        details.update({row[0].id: row[:3] for row in rows})
    lrank = sorted(lexical, key=lexical.get, reverse=True)[:40]
    srank = sorted(semantic, key=semantic.get, reverse=True)
    ranking = fuse(lrank, srank)
    for identifier in sorted(ranking, key=ranking.get, reverse=True)[:12]:
        item, document, origin = details[identifier]
        if not preview and not safe_excerpt(item.excerpt, item.topic):
            continue
        result["hits"].append(cite(origin, document) | {"chunk_id": item.id, "heading": item.heading, "topic": item.topic,
            "project_id": document.project_id, "excerpt": item.excerpt, "status": document.status,
            "lexical_score": lexical.get(item.id), "semantic_score": semantic.get(item.id), "fusion_score": ranking[item.id]})
    if not preview:
        usable = [hit for hit in result["hits"] if explicitly_matched or (context_id and primary) or hit["lexical_score"]]
        chosen = []
        if len(matches) == 2:
            for item in matches:
                best = next((hit for hit in usable if hit["project_id"] == item["id"]), None)
                if best:
                    chosen.append(best)
            if len(chosen) != 2:
                chosen = []
        else:
            chosen = usable[:1]
        if chosen:
            result.update(outcome="grounded", answer=f"{ACCORDING[language]}. " + " ".join(hit["excerpt"] for hit in chosen),
                          citations=[{key: hit[key] for key in ("document_id", "title", "heading", "url", "version", "verified_at")} for hit in chosen])
    elif result["hits"]:
        result.update(outcome="preview", answer=result["hits"][0]["excerpt"])
    result["hits"] = result["hits"][:5]
    return await finish()
