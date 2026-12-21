"""Local-only simulated media pressure test and a separate virtual one-hour schedule."""
import argparse
import asyncio
from base64 import b64encode
from collections import Counter
from contextlib import suppress
import sys
from datetime import datetime
import heapq
import json
import os
from random import Random
from statistics import median
from time import perf_counter, process_time
from urllib.parse import urlsplit
from uuid import uuid4

import httpx2
from websockets.asyncio.client import connect

from evaluation.retrieval import peak_mb

ROOT = "/api/v1/telephony"


def stats(values):
    if not values:
        return {"count": 0}
    ordered = sorted(values)
    return {"count": len(values), "median": round(median(values), 2),
            "p95": round(ordered[max(0, (95 * len(values) + 99) // 100 - 1)], 2),
            "max": round(ordered[-1], 2)}


def virtual_hour(slots):
    rng = Random(7291)
    outcomes, queue, running, sample = Counter(), [], [], []
    drains, peak = 0, 0
    for index in range(300):
        arrival = 12 * index
        category = rng.choices(["answered", "busy", "unanswered", "rejected"], weights=[65, 8, 24, 3])[0]
        ringing = rng.randint(2, 7) if category in {"busy", "rejected"} else rng.randint(10, 34)
        duration = rng.randint(28, 180) if category == "answered" else 0
        outcomes[category] += 1
        drains += duration
        while running and running[0] <= arrival:
            heapq.heappop(running)
        started = arrival if len(running) < slots else heapq.heappop(running)
        heapq.heappush(running, started + ringing + duration)
        peak = max(peak, len(running))
        sample.append(started-arrival)
        queue.append(started)
    return {"attempts_scheduled": 300, "attempts_started_in_hour": sum(item < 3600 for item in queue),
            "outcomes": dict(outcomes), "connected_seconds": drains, "max_active_calls": peak,
            "queue_seconds": stats(sample), "last_completion_seconds": max(running), "model": "virtual clock, no media or HTTP"}


async def frame(socket, predicate):
    while True:
        data = json.loads(await socket.recv())
        if data.get("data", {}).get("type") == "closed":
            raise RuntimeError(data["data"]["message"])
        if predicate(data):
            return data


async def wait_turn(socket, text):
    match = await frame(socket, lambda msg: msg.get("data", {}).get("role") == "assistant"
                        and text in msg["data"]["text"])
    checkpoint = await frame(socket, lambda msg: msg.get("event") == "checkpoint")
    return match, checkpoint


async def media(origin, cookie, call, barrier, *, browser_origin, delay, ready):
    stream = uuid4().hex
    voiced = b64encode((bytes([156])*10 + bytes([28])*10)*8).decode()
    silence = b64encode(bytes([255])*160).decode()
    async with connect("ws" + origin[4:] + ROOT + "/media/" + call["id"], origin=browser_origin,
                       additional_headers={"Cookie": cookie}, open_timeout=10) as socket:
        async def send(data):
            await socket.send(json.dumps(data))

        await send({"event":"start", "start":{"callId":call["provider_reference"], "streamId":stream,
            "tracks":["inbound"], "mediaFormat":{"encoding":"audio/x-mulaw", "sampleRate":8000}}})
        _, greeting = await wait_turn(socket, "AI assistant")
        await send(greeting | {"event":"playedStream"})
        ready.add(call["id"])
        async def heartbeat():
            while True:
                await asyncio.sleep(4)
                await send({"event":"control", "control":{"type":"ping"}})
        keepalive = asyncio.create_task(heartbeat())
        try:
            await asyncio.wait_for(barrier.wait(), 35)
            await asyncio.sleep(delay)
        finally:
            keepalive.cancel()
            await asyncio.gather(keepalive, return_exceptions=True)
        await send({"event":"control", "control":{"type":"mock_turn", "text":"Yes"}})
        _, first = await wait_turn(socket, "How can I help")
        await send(first | {"event":"playedStream"})
        await send({"event":"control", "control":{"type":"mock_turn", "text":"What is the price?"}})
        _, second = await wait_turn(socket, "confirmed information")

        # Leave the last output queued, then inject a genuine voiced G.711 burst.
        first_frame = perf_counter()
        async def burst():
            for index in range(32):
                await send({"event":"media", "streamId":stream, "sequenceNumber":index+1,
                            "media":{"track":"inbound", "payload":voiced if index < 9 else silence}})
                await asyncio.sleep(.020)
        sender = asyncio.create_task(burst())
        try:
            await frame(socket, lambda msg: msg.get("event") == "clearAudio")
            interruption = (perf_counter() - first_frame) * 1000
            # A delayed acknowledgement cannot restore obsolete audio.
            await send(second | {"event":"playedStream"})
            await sender
            await frame(socket, lambda msg: msg.get("event") == "checkpoint" and msg.get("name") != second["name"])
            await send({"event":"stop", "streamId":stream})
            await socket.wait_closed()
            return interruption
        finally:
            sender.cancel()
            await asyncio.gather(sender, return_exceptions=True)


async def real_local(origin, waves, stagger_seconds):
    origin = origin.rstrip("/")
    url = urlsplit(origin)
    if url.scheme != "http" or url.hostname not in {"localhost", "127.0.0.1"} or url.path or url.query or url.fragment:
        raise SystemExit("Use a loopback HTTP development API")
    bounds = httpx2.Limits(max_connections=20, max_keepalive_connections=20)
    start_cpu = process_time()
    async with httpx2.AsyncClient(base_url=origin, trust_env=False, timeout=12, limits=bounds,
                                 headers={"Origin":origin.replace(":8000", ":5173")}) as client:
        def safe_value(response, operation):
            if response.status_code >= 400:
                raise RuntimeError(f"{operation}: HTTP {response.status_code} ({response.json().get('detail','unknown')})")
            return response.json()

        async def post(path, data=None):
            return safe_value(await client.post(path, json=data), path)

        async def get(path):
            return safe_value(await client.get(path), path)

        await post("/api/v1/auth/login", {"organization":os.environ["YA_E2E_ORGANIZATION"], "email":os.environ["YA_E2E_EMAIL"],
                                         "password":os.environ["YA_E2E_PASSWORD"]})
        browser_origin = client.headers["Origin"]
        cookie = "; ".join(f"{key}={value}" for key, value in client.cookies.items())
        options = await get(ROOT + "/options")
        if options["mode"] != "mock" or options["disabled"]:
            raise SystemExit("The local API must be in active mock mode")
        await post(ROOT + "/fixtures?amount=" + str(max(waves)))
        fixture = await post("/api/v1/agents", {"name":"Telephone benchmark "+uuid4().hex[:9], "language":"en-IN"})
        contacts = (await get(ROOT + "/options"))["contacts"]
        overall = []
        for amount in waves:
            barrier = asyncio.Barrier(amount)
            ready = set()
            wave_time = perf_counter()

            async def exercise(contact, delay):
                call = await post(ROOT + "/calls", {"key":uuid4().hex, "agent_id":fixture["id"],
                                  "contact_id":contact["id"], "language":"en-IN", "scenario":"manual"})
                path = ROOT + "/calls/" + call["id"]
                began = perf_counter()
                try:
                    async with asyncio.timeout(75):
                        while (detail := await get(path+"/status"))["status"] != "ringing":
                            if detail["status"] in {"cancelled","failed","completed"}:
                                raise RuntimeError("Terminal call before ringing")
                            await asyncio.sleep(.33 + (int(contact["id"][-2:], 16) % 7) / 35)
                        await post(path + "/event", {"target":"answered", "key":uuid4().hex})
                        detail = (await get(path+"/status")) | {"id":call["id"]}
                        # Use the API URL for the socket, with the browser's trusted Origin header.
                        latency = await media(origin, cookie, detail, barrier, browser_origin=browser_origin,
                                              delay=delay, ready=ready)
                        while (await get(path+"/status"))["status"] not in {"completed", "failed", "cancelled"}:
                            await asyncio.sleep(.25)
                        completed = await get(path)
                        if completed["status"] != "completed":
                            raise RuntimeError("Unexpected terminal state: " + completed["status"])
                        start = datetime.fromisoformat(completed["started_at"])
                        queued = datetime.fromisoformat(completed["created_at"])
                        return {"queue_ms":(start-queued).total_seconds()*1000, "clear_ms":latency,
                                "server_response_ms":completed["usage"].get("response_ms", []),
                                "server_clear_ms":completed["usage"].get("interruption_ms", []),
                                "decode_ms":completed["usage"].get("decode_ms", []),
                                "seconds":round(perf_counter()-began,2)}
                except Exception:
                    with suppress(Exception):
                        await post(path + "/event", {"target":"cancelled", "key":uuid4().hex})
                    raise

            results = await asyncio.gather(*(exercise(contact, i * stagger_seconds / max(1, amount - 1))
                                             for i, contact in enumerate(contacts[:amount])), return_exceptions=True)
            completed = [result for result in results if not isinstance(result, BaseException)]
            errors = Counter(f"{type(result).__name__}: {result}" for result in results if isinstance(result, BaseException))
            overall.append({"requested":amount, "ready_sessions":len(ready), "completed":len(completed),
                            "all_reached_ready_barrier":len(ready)==amount,
                            "wall_seconds":round(perf_counter()-wave_time,2), "failures":dict(errors),
                            "queue_ms":stats([item["queue_ms"] for item in completed]),
                            "socket_clear_ms":stats([item["clear_ms"] for item in completed]),
                            **{key:stats([value for item in completed for value in item[key]])
                               for key in ("server_response_ms","server_clear_ms","decode_ms")}})
            print(f"Completed simulated wave {amount}: {len(completed)}", file=sys.stderr)
        return {"waves":overall, "stagger_seconds":stagger_seconds, "client_cpu_seconds":round(process_time()-start_cpu,2),
                "client_peak_rss_mib":round(peak_mb() or 0,1)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--virtual-only", action="store_true")
    parser.add_argument("--origin", default="http://127.0.0.1:8000")
    parser.add_argument("--waves", type=int, nargs="+", default=[5,10,25,50])
    parser.add_argument("--stagger-seconds", type=float, default=0)
    options = parser.parse_args()
    if any(not 1 <= count <= 50 for count in options.waves) or not 0 <= options.stagger_seconds <= 10:
        parser.error("Use wave sizes from 1–50 and a stagger from 0–10 seconds")
    output = {"virtual_hour": virtual_hour(max(options.waves))}
    if not options.virtual_only:
        output["loopback"] = asyncio.run(real_local(options.origin, options.waves, options.stagger_seconds))
    print(json.dumps(output, indent=2))
    if not options.virtual_only and any(item["completed"] != item["requested"] for item in output["loopback"]["waves"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
