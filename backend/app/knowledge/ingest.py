"""Inspect the official public site without storing documents."""
import argparse
import asyncio
import json
from pathlib import Path

from app.knowledge.website import CrawlError, Fetcher, crawl, website_client


async def scan(limit):
    async with asyncio.timeout(95), website_client() as client:
        pages, summary = await crawl(Fetcher(client), limit)
    return summary | {"documents": [
        {"url": page.url, "title": page.title, "project": page.project, "processing": page.processing,
         "content_hash": page.content_hash, "characters": len(page.content)} for page in pages
    ]}


def main():
    arguments = argparse.ArgumentParser(description=__doc__)
    arguments.add_argument("--limit", type=int, choices=range(1, 46), default=45, metavar="1-45")
    arguments.add_argument("--output", type=Path, help="Optional JSON inventory file")
    args = arguments.parse_args()
    try:
        result = json.dumps(asyncio.run(scan(args.limit)), ensure_ascii=True, indent=2)
    except (CrawlError, TimeoutError) as error:
        raise SystemExit(str(error) or "Website crawl timed out") from None
    if args.output:
        with args.output.open("x", encoding="utf-8") as file:
            file.write(result + "\n")
    else:
        print(result)


if __name__ == "__main__":
    main()
