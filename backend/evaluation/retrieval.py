"""Measure three ranking methods against the frozen synthetic benchmark."""
import argparse
import csv
import json
import math
import os
import statistics
import sys
from pathlib import Path
from time import perf_counter, process_time

import numpy as np

from app.knowledge.embedding import CpuEncoder
from app.knowledge.retrieval import match_projects
from app.knowledge.text import bm25, classify, fuse, terms

FOLDER = Path(__file__).resolve().parent
PROJECTS = [
    {"id": "a", "name": "Cedar Loom", "region": "Echo Ward", "aliases": ["సీడర్ లూమ్", "सीडर लूम"]},
    {"id": "b", "name": "Banyan Grove", "region": "Fern Taluk", "aliases": ["బన్యన్ గ్రోవ్", "बनयन ग्रोव"]},
]
# Fictional public-facing evidence created specifically for QA. These fixtures describe no actual property.
CORPUS = {
    "a-amen": ("Amenities", "A children's playground, herb garden and a shaded walking path are listed at Cedar Loom."),
    "a-loc": ("Location", "Cedar Loom is in Echo Ward, Moss District, near the Old Mill junction."),
    "a-infra": ("Infrastructure", "Cedar Loom notes internal roads, stormwater drainage, water pipes and underground utilities."),
    "a-land": ("Landmarks", "Rose Finch School is the named landmark for Cedar Loom."),
    "a-about": ("Overview", "Cedar Loom is a residential layout concept with an orchard-themed public space."),
    "b-amen": ("Amenities", "Banyan Grove lists a reading pavilion, garden park and a sheltered seating area."),
    "b-loc": ("Location", "Banyan Grove is located in Fern Taluk, Willow District."),
    "b-infra": ("Infrastructure", "The Banyan Grove brochure describes surfaced roads, storm drains and electrical conduits."),
    "b-land": ("Landmarks", "The landmark listed for Banyan Grove is Sandhill Railway Station."),
    "b-about": ("Overview", "Banyan Grove is a residential project concept with a tree-lined central lane."),
    "nri": ("NRI", "Overseas customers can contact the enquiry desk for remote discussions and assistance."),
    "company": ("Company", "The fictional real estate workspace handles enquiries about residential layouts."),
    "contact": ("Contact", "Use the synthetic workspace enquiry form to contact the sales office."),
    "faq": ("FAQ", "A site visit enquiry starts by selecting a project and discussing times with the sales team."),
    "other-road": ("Infrastructure", "The staging site describes temporary access for maintenance vehicles."),
    "other-garden": ("Amenities", "The office garden is a facility for weekday staff only."),
}


def expected(target):
    if target == "compare-amen":
        return {"a-amen", "b-amen"}
    if target == "compare-loc":
        return {"a-loc", "b-loc"}
    return {target} if target in CORPUS else set()


def peak_mb():
    if os.name != "nt":
        import resource
        value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return value / (1024 * 1024 if sys.platform == "darwin" else 1024)
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("page_faults", wintypes.DWORD)] + [
            (name, ctypes.c_size_t) for name in ("peak", "rss", "peak_paged", "paged", "peak_nonpaged",
                                               "nonpaged", "pagefile", "peak_pagefile")]
    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    process = ctypes.windll.kernel32.GetCurrentProcess
    process.restype = wintypes.HANDLE
    read = ctypes.windll.psapi.GetProcessMemoryInfo
    read.argtypes = (wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD)
    read.restype = wintypes.BOOL
    return counters.peak / 1024 ** 2 if read(process(), ctypes.byref(counters), counters.cb) else None


def metrics(pairs):
    results = {"recall@1": [], "recall@3": [], "recall@5": [], "mrr@5": [], "ndcg@5": []}
    for relevant, rank in pairs:
        for k in (1, 3, 5):
            results[f"recall@{k}"].append(len(relevant.intersection(rank[:k])) / len(relevant))
        results["mrr@5"].append(next((1 / i for i, item in enumerate(rank[:5], 1) if item in relevant), 0))
        dcg = sum(1 / math.log2(i + 1) for i, item in enumerate(rank[:5], 1) if item in relevant)
        ideal = sum(1 / math.log2(i + 1) for i in range(1, min(5, len(relevant)) + 1))
        results["ndcg@5"].append(dcg / ideal)
    return {key: round(statistics.mean(values), 4) for key, values in results.items() if values}


def latency(values):
    return {"median_ms": round(statistics.median(values), 2),
            "p95_ms": round(sorted(values)[math.ceil(.95 * len(values)) - 1], 2)}


def run(encoder, split):
    cpu_started = process_time()
    init = perf_counter()
    keys = list(CORPUS)
    vectors = np.array(encoder.encode([f"{heading}\n{body}" for heading, body in CORPUS.values()]))
    indexing = (perf_counter() - init) * 1000
    document_terms = {key: terms(" ".join(value), classify(value[0], section=True))
                      for key, value in CORPUS.items()}
    with (FOLDER / f"{split}.tsv").open(encoding="utf-8", newline="") as stream:
        cases = list(csv.DictReader(stream, delimiter="\t"))
    evaluations = {}
    inference, total = [], []
    misses = []
    for case in cases:
        start = perf_counter()
        query, target = case["query"], case["target"]
        language, context = case["language"], case["context"]
        goal = expected(target)
        lex = bm25(terms(query, classify(query)), document_terms)
        matched = match_projects(query, PROJECTS)
        if not matched and context:
            matched = [item for item in PROJECTS if item["id"] == context]
        start_embed = perf_counter()
        vector = encoder.encode([query], query=True)[0]
        inference.append((perf_counter() - start_embed) * 1000)
        similarity = dict(zip(keys, vectors @ vector, strict=True))
        lrank = sorted(lex, key=lex.get, reverse=True)
        srank = sorted(similarity, key=similarity.get, reverse=True)
        fusion = fuse(lrank, srank)
        hrank = sorted(fusion, key=fusion.get, reverse=True)
        total.append((perf_counter() - start) * 1000)
        if not goal:
            continue
        row = {"lexical": (goal, lrank), "semantic": (goal, srank), "hybrid": (goal, hrank)}
        for group in ("all", language):
            evaluations.setdefault(group, []).append(row)
        if not goal.intersection(hrank[:5]):
            misses.append({"id": case["id"], "target": target, "top": hrank[:5],
                           "classified": classify(query), "projects": [m["id"] for m in matched]})
    return {"questions": len(cases), "supported": len(evaluations["all"]),
            "metrics": {group: {method: metrics([row[method] for row in rows])
                                  for method in ("lexical", "semantic", "hybrid")}
                        for group, rows in evaluations.items()},
            "embedding": latency(inference), "ranking_total": latency(total), "index_ms": round(indexing, 2),
            "cpu_seconds": round(process_time() - cpu_started, 2), "peak_rss_mib": round(peak_mb() or 0, 1),
            "errors": misses}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model_dir", type=Path)
    parser.add_argument("--family", choices=("e5", "minilm"), default="e5")
    parser.add_argument("--split", choices=("development", "held-out"), required=True)
    options = parser.parse_args()
    encoder = CpuEncoder(options.model_dir, options.family)
    print(json.dumps(run(encoder, options.split), indent=2))


if __name__ == "__main__":
    main()
