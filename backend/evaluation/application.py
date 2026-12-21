"""Run grounded-answer evaluation against an isolated local PostgreSQL corpus."""
import asyncio
import csv
import json
import secrets
from collections import defaultdict
from pathlib import Path
from statistics import mean
from uuid import uuid4

import psycopg
from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy.engine import make_url

from app.config import Settings
from app.database import create_database, selector_loop_factory, set_tenant
from app.knowledge.embedding import local_encoder
from app.knowledge.models import ProjectKnowledge
from app.knowledge.retrieval import retrieve
from app.knowledge.store import add_version, get_source, index_document, now
from app.models import RealEstateProject
from app.provision import provision_runtime
from evaluation.retrieval import CORPUS, FOLDER, PROJECTS, expected, latency, metrics

LANGUAGES = {"en": "en-IN", "te": "te-IN", "hi": "hi-IN", "mix": "te-IN"}


def driver(url):
    return url.set(drivername="postgresql").render_as_string(hide_password=False)


async def evaluate(settings):
    encoder = local_encoder()
    if encoder is None:
        raise SystemExit("Install the pinned local model before running application evaluation")
    engine, sessions = create_database(settings)
    org, actor = uuid4(), uuid4()
    with psycopg.connect(driver(make_url(settings.migration_database_url.get_secret_value()))) as control:
        control.execute("INSERT INTO organizations (id,slug,name) VALUES (%s,%s,%s)",
                        (org, "evaluation", "Fictional retrieval evaluation"))
        control.execute("INSERT INTO users (id,organization_id,email,password_hash,role,active) VALUES (%s,%s,%s,%s,%s,%s)",
                        (actor, org, "fixture@example.invalid", "disabled-evaluation-user", "admin", False))
    try:
        async with sessions() as db:
            await set_tenant(db, org)
            project_ids = {}
            for p in PROJECTS:
                item = RealEstateProject(organization_id=org, name=p["name"], region=p["region"], verified_at=now())
                db.add(item)
                await db.flush()
                project_ids[p["id"]] = item.id
            doc_keys, embedding_count = {}, 0
            for key, (heading, excerpt) in CORPUS.items():
                source = await get_source(db, org, "upload", key, key)
                project = project_ids.get(key.split("-")[0])
                doc, _ = await add_version(db, org, source, key, f"# {heading}\n{excerpt}", None, "ready", project_id=project)
                doc.status, doc.verified_at = "approved", now()
                doc_keys[doc.id] = key
                embedding_count += await index_document(db, org, doc, encoder)
                if key in {"a-about", "b-about"}:
                    item = PROJECTS[0 if key[0] == "a" else 1]
                    db.add(ProjectKnowledge(organization_id=org, project_id=project, document_id=doc.id,
                                            aliases=item["aliases"], attributes={"location": item["region"]}))
            await db.commit()
        out = {"fixture_documents": len(CORPUS), "fixture_chunks": embedding_count, "models": encoder.identity}
        for split in ("development", "held-out"):
            with (FOLDER / f"{split}.tsv").open(encoding="utf-8", newline="") as source:
                cases = list(csv.DictReader(source, delimiter="\t"))
            groups = defaultdict(list)
            misses = []
            durations = []
            project_success = []
            unsupported_success = []
            answer_success = []
            clarify_success = []
            async with sessions() as db:
                await set_tenant(db, org)
                for case in cases:
                    result = await retrieve(db, org, actor, case["query"], LANGUAGES[case["language"]],
                                            context_id=project_ids.get(case["context"]), encoder=encoder)
                    target = case["target"]
                    goal = expected(target)
                    hits = [doc_keys[item["document_id"]] for item in result["hits"]]
                    sources = {doc_keys[item["document_id"]] for item in result["citations"]}
                    outcome = result["outcome"]
                    durations.append(result["latency_ms"])
                    if goal:
                        answer_ok = outcome == "grounded" and sources == goal
                        answer_success.append(answer_ok)
                        groups["all"].append((goal, hits))
                        groups[case["language"]].append((goal, hits))
                        required_project = {project_ids[key[0]] for key in goal if key[:2] in {"a-", "b-"}}
                        if required_project:
                            actual_projects = {p["id"] for p in result["projects"]}
                            if not actual_projects and outcome == "grounded":
                                actual_projects = {item["project_id"] for item in result["hits"][:1]}
                            project_success.append(required_project == actual_projects)
                        success = answer_ok
                    elif target == "clarify":
                        success = outcome == "clarify"
                        clarify_success.append(success)
                    else:
                        success = outcome in {"abstain", "no_match"} and not sources
                        unsupported_success.append(success)
                    if not success:
                        misses.append({"id": case["id"], "target": target, "outcome": outcome, "topic": result["topic"],
                                       "sources": sorted(sources), "top_hits": hits})
                await db.commit()
            out[split] = {"questions": len(cases), "grounded": round(mean(answer_success), 4),
                          "project_accuracy": round(mean(project_success), 4),
                          "abstention": round(mean(unsupported_success), 4),
                          "clarification": round(mean(clarify_success), 4),
                          "latency": latency(durations), "reranked": {group: metrics(items) for group, items in groups.items()},
                          "critical_unsupported_answers": sum(row["target"] == "abstain" and row["outcome"] == "grounded" for row in misses),
                          "errors": misses}
        return out
    finally:
        await engine.dispose()


def main():
    settings = Settings()
    if not settings.migration_database_url:
        raise SystemExit("Configure existing local PostgreSQL using scripts/use-local-services.ps1")
    admin = make_url(settings.migration_database_url.get_secret_value())
    if admin.host not in {"localhost", "127.0.0.1", "::1"}:
        raise SystemExit("Application evaluation requires a local PostgreSQL endpoint")
    namespace = "knowledge_eval_" + uuid4().hex[:12]
    scratch_admin = admin.set(database=namespace)
    runtime = scratch_admin.set(username=namespace, password=secrets.token_hex(24))
    import os

    os.environ["YA_MIGRATION_DATABASE_URL"] = scratch_admin.render_as_string(hide_password=False)
    os.environ["YA_DATABASE_URL"] = runtime.render_as_string(hide_password=False)
    scratch = Settings()
    temporary = sql.Identifier(namespace)
    with psycopg.connect(driver(admin), autocommit=True) as control:
        control.execute(sql.SQL("CREATE DATABASE {}").format(temporary))
        try:
            command.upgrade(Config(str(Path(__file__).resolve().parents[1] / "alembic.ini")), "head")
            provision_runtime(scratch)
            with asyncio.Runner(loop_factory=selector_loop_factory) as runner:
                results = runner.run(evaluate(scratch))
            print(json.dumps(results, indent=2))
        finally:
            control.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(temporary))
            control.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(temporary))


if __name__ == "__main__":
    main()
