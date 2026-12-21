import asyncio
import os
import ipaddress
import re
import socket
import ssl
from collections import deque
from dataclasses import dataclass, field
from time import monotonic
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import httpx2
import truststore
from bs4 import BeautifulSoup
from defusedxml import ElementTree

from app.knowledge.documents import DocumentError, MAX_UPLOAD, extract_isolated
from app.knowledge.text import clean, digest

ROOT = "https://www.yoshithainfra.in/"
HOSTS = frozenset(("www.yoshithainfra.in", "yoshithainfra.in"))
USER_AGENT = "YoshithaAgentKnowledge/1.0"
MAX_HTML = 1_500_000
SEEDS = ("", "about-us.html", "ongoing-projects.html", "completed-projects.html", "nri-support.html",
         "contact-us.html", "stellar-estate.html", "supreme-zone.html", "eminent-emphire.html", "dharani-enclave.html",
         "green-valley.html", "ssr-green-meadows.html", "yoshithas-woxridge.html")
DIRECTORIES = {"ongoing-projects.html", "completed-projects.html"}
PAGE_MARKERS = re.compile(r"about|contact|ongoing|completed|projects?|nri|faq|brochure|stellar|supreme|eminent|dharani|green|meadow|wox|land[-_]?mark|hillview|serenity|layout|\.pdf$", re.I)
BLOCKED_PATH = re.compile(r"(?:^|/)(?:admin|api|account|login|auth|wp-admin|cdn-cgi|upload|form-handler)(?:/|\.|$)", re.I)
TEMPLATE = re.compile(r"new damietta|el-mahalla|dsngrid|lorem ipsum|copyright|all rights reserved|click here|enquire now|premium html template", re.I)


class CrawlError(Exception):
    pass


def approved_url(value: str, base=ROOT) -> str:
    if len(value) > 600 or any(c.isspace() or ord(c) < 32 or c == "\\" for c in value):
        raise CrawlError("Malformed URL")
    try:
        parts = urlsplit(urljoin(base, value))
        path = unquote(parts.path)
        valid_host = (parts.scheme == "https" and parts.hostname in HOSTS and parts.port in (None, 443)
                      and parts.username is None and parts.password is None)
    except ValueError:
        raise CrawlError("Malformed URL") from None
    if (not valid_host or parts.query or any(c.isspace() or ord(c) < 32 or c in "\\%?#" for c in path)
            or any(part in {".", ".."} for part in path.split("/")) or BLOCKED_PATH.search(path)):
        raise CrawlError("Link is outside the approved public website scope")
    return urlunsplit(("https", parts.hostname, parts.path or "/", "", ""))


async def public_address(host: str) -> str:
    records = await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM), 5)
    addresses = [ipaddress.ip_address(item[4][0]) for item in records]
    if not addresses or any(not ip.is_global or ip.is_multicast or (getattr(ip, "ipv4_mapped", None) and not ip.ipv4_mapped.is_global)
                            for ip in addresses):
        raise CrawlError("DNS did not resolve exclusively to globally reachable addresses")
    return str(next((ip for ip in addresses if ip.version == 4), addresses[0]))


class Fetcher:
    def __init__(self, client: httpx2.AsyncClient):
        self.client = client
        self.next_time = 0.0
        self.delay = 0.60
        self.robots = None

    async def __call__(self, url: str, maximum: int) -> tuple[int, str, bytes, str]:
        for _ in range(4):
            url = approved_url(url)
            parts = urlsplit(url)
            if parts.hostname != urlsplit(ROOT).hostname:
                raise CrawlError("Website redirects and links must stay on the canonical host")
            if self.robots is None and parts.path != "/robots.txt":
                raise CrawlError("robots.txt redirects must stay on the robots path")
            if self.robots is not None and not self.robots.can_fetch(USER_AGENT, url):
                raise CrawlError("The published robots rules disallow this resource")
            await asyncio.sleep(max(0, self.next_time - monotonic()))
            self.next_time = monotonic() + self.delay
            try:
                ip = await public_address(parts.hostname)
                pinned = f"https://{'[' + ip + ']' if ':' in ip else ip}{parts.path}"
                async with asyncio.timeout(13):
                    async with self.client.stream("GET", pinned, headers={"Host": parts.hostname, "User-Agent": USER_AGENT,
                                                                          "Accept-Encoding": "identity"},
                                                  extensions={"sni_hostname": parts.hostname}, follow_redirects=False) as reply:
                        if reply.status_code in {301, 302, 303, 307, 308}:
                            url = approved_url(reply.headers.get("location", ""), url)
                            continue
                        mime = reply.headers.get("content-type", "").split(";")[0].strip().lower()
                        if reply.status_code != 200:
                            return reply.status_code, mime, b"", url
                        length = reply.headers.get("content-length", "")
                        if length.isdecimal() and len(length) < 13 and int(length) > maximum:
                            raise CrawlError("The website response exceeded the size limit")
                        if reply.headers.get("content-encoding", "identity").lower() != "identity":
                            raise CrawlError("Encoded website response is unsupported")
                        data = bytearray()
                        async for block in reply.aiter_raw():
                            if len(data) + len(block) > maximum:
                                raise CrawlError("The website response exceeded the size limit")
                            data.extend(block)
                        return reply.status_code, mime, bytes(data), url
            except (OSError, httpx2.HTTPError, TimeoutError) as error:
                if "CERTIFICATE_VERIFY_FAILED" in str(error):
                    raise CrawlError("Website TLS certificate verification failed") from None
                raise CrawlError(f"Website transport failed ({type(error).__name__})") from None
        raise CrawlError("Too many website redirects")


@dataclass
class Page:
    url: str
    title: str
    content: str
    links: list[tuple[str, str]] = field(default_factory=list)
    project: str | None = None
    metadata: dict = field(default_factory=dict)
    content_hash: str = ""
    processing: str = "ready"


def parse_html(url: str, data: bytes, project_hint: str | None = None) -> Page:
    soup = BeautifulSoup(data, "html.parser")
    for tag in soup.select("script, style, template, noscript, svg, iframe, [hidden], [aria-hidden='true']"):
        tag.decompose()
    for tag in soup.select("[style]"):
        if re.search(r"display\s*:\s*none|visibility\s*:\s*hidden", tag.get("style", ""), re.I):
            tag.decompose()
    links = []
    for link in soup.find_all("a", href=True, limit=1200):
        href = link.get("href", "").split("#", 1)[0]
        if not href:
            continue
        try:
            target = approved_url(href, url)
        except CrawlError:
            continue
        heading = link.find(re.compile(r"h[1-6]"))
        label = " ".join(clean((heading or link).get_text(" ", strip=True)).split())[:150]
        links.append((target, label))
    for tag in soup.select("nav, header, footer, aside, form, .header, .footer, .main-menu, .navbar, .menu, .copyright, .dsn-loader, .socials, .modal"):
        tag.decompose()
    main = soup.find("main") or soup.find(id="main_root") or soup.body or soup
    heading = main.find(re.compile(r"h[1-3]"))
    label = clean(heading.get_text(" ", strip=True)) if heading else ""
    tab_title = clean(soup.title.get_text(" ", strip=True)) if soup.title else ""
    title = (project_hint or (label if any(c.isalpha() for c in label) else tab_title) or tab_title
             or urlsplit(url).path.rsplit("/", 1)[-1] or "Yoshitha Infra")[:200]
    output = []
    seen = set()
    groups: dict[str, list[str]] = {}
    current = "overview"
    for tag in main.find_all(["h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "tr"], limit=1000):
        if tag.find_parent(["li", "tr"], recursive=True) is not None:
            continue
        value = clean(tag.get_text(" ", strip=True))
        if not value or TEMPLATE.search(value) or value.casefold() in seen:
            continue
        seen.add(value.casefold())
        if tag.name.startswith("h"):
            from app.knowledge.text import classify

            current = classify(value, section=True) or "overview"
            output.append("# " + value[:200])
        else:
            normalized = value.replace("\n", " ")
            output.append(normalized)
            groups.setdefault(current, []).append(normalized[:350])
    body = "\n".join(output)[:110_000]
    published_refs = list(dict.fromkeys(re.findall(r"\b(?:RERA|HMDA|DTCP|APCRDA)\b[^\n.]{0,85}", body, re.I)))[:10]
    metadata = {"description": groups.get("overview", [])[:3], "locations": groups.get("location", [])[:10],
                "amenities": groups.get("amenities", [])[:20], "infrastructure": groups.get("infrastructure", [])[:20],
                "landmarks": groups.get("landmarks", [])[:20], "specifications": groups.get("dimensions", [])[:12],
                "published_approval_references": published_refs, "published_name": project_hint,
                "aliases": [label] if project_hint and label and label.casefold() != project_hint.casefold() else [],
                "category": "plotted development" if re.search(r"\b(?:plots|plotting|plotted)\b", body, re.I) else None}
    if context := {"about-us.html": "company", "nri-support.html": "nri", "contact-us.html": "contact",
                   "faq.html": "faq", "faqs.html": "faq"}.get(urlsplit(url).path.rsplit("/", 1)[-1]):
        metadata["default_topic"] = context
    return Page(url, title, body, links, project_hint, metadata, digest(body), "ready" if body else "failed")


async def crawl(fetch, limit=45) -> tuple[list[Page], dict]:
    status, _, data, _ = await fetch(urljoin(ROOT, "robots.txt"), 128 * 1024)
    if status not in {200, 404, 410}:
        raise CrawlError(f"robots.txt could not be checked (HTTP {status})")
    robots = RobotFileParser()
    robots.parse(data.decode("utf-8", "replace").splitlines() if status == 200 else [])
    delay = robots.crawl_delay(USER_AGENT) or robots.crawl_delay("*")
    rate = robots.request_rate(USER_AGENT) or robots.request_rate("*")
    if hasattr(fetch, "delay"):
        fetch.robots = robots
        fetch.delay = max(fetch.delay, delay or 0, rate.seconds / rate.requests if rate and rate.requests else 0)
        if fetch.delay > 30:
            raise CrawlError("Published crawl limits require a slower offline ingestion schedule")
    def can_fetch(url):
        return robots.can_fetch(USER_AGENT, url)

    queue = deque((approved_url(seed), None) for seed in SEEDS if seed)
    queue.appendleft((ROOT, None))
    sitemaps = deque(robots.site_maps() or [urljoin(ROOT, "sitemap.xml")])
    sitemap_count = 0
    checked_sitemaps = set()
    failures = []
    while sitemaps and len(checked_sitemaps) < 3:
        url = sitemaps.popleft()
        if url in checked_sitemaps:
            continue
        checked_sitemaps.add(url)
        try:
            url = approved_url(url)
            if not can_fetch(url):
                continue
            http, _, body, _ = await fetch(url, MAX_HTML)
            if http != 200:
                continue
            root = ElementTree.fromstring(body)
            sitemap_count += 1
            for location in list(root.iterfind(".//{*}loc"))[:300]:
                try:
                    target = approved_url((location.text or "").strip())
                except CrawlError:
                    continue
                if target.endswith(".xml"):
                    sitemaps.append(target)
                elif PAGE_MARKERS.search(urlsplit(target).path):
                    queue.append((target, None))
        except (ValueError, CrawlError, ElementTree.ParseError):
            failures.append({"url": ROOT, "reason": "Sitemap was malformed, unavailable or outside scope"})
    pages = []
    seen = set()
    projects = {}
    while queue and len(seen) < limit:
        url, hint = queue.popleft()
        if url in seen or not can_fetch(url):
            continue
        seen.add(url)
        try:
            http, mime, data, final = await fetch(url, MAX_UPLOAD if url.lower().endswith(".pdf") else MAX_HTML)
            if not can_fetch(final):
                continue
            if http != 200:
                failures.append({"url": url, "reason": f"HTTP {http}"})
                continue
            if final != url and final in seen:
                continue
            seen.add(final)
            if mime == "application/pdf" and data.startswith(b"%PDF-"):
                content, state = await asyncio.to_thread(extract_isolated, data, "pdf")
                page = Page(final, final.rsplit("/", 1)[-1], content, project=hint, content_hash=digest(content), processing=state)
            elif mime in {"text/html", "application/xhtml+xml"}:
                page = parse_html(final, data, projects.get(url, hint))
            else:
                continue
            parent_directory = final.rsplit("/", 1)[-1] in DIRECTORIES
            for target, label in page.links:
                if parent_directory and label and not TEMPLATE.search(label) and target not in {final, ROOT} and (
                    target.endswith(".html") and target.rsplit("/", 1)[-1] not in SEEDS[:6]
                    and not re.search(r"\b(?:contact|home|support|projects|about|read more|view details)\b", label, re.I)
                ):
                    projects[target] = label
                if target not in seen and (PAGE_MARKERS.search(urlsplit(target).path) or target in projects):
                    queue.append((target, projects.get(target) or (page.project if target.lower().endswith(".pdf") else None)))
            pages.append(page)
        except (CrawlError, DocumentError) as error:
            failures.append({"url": url, "reason": str(error)})
    for page in pages:
        if page.url in projects and page.project is None:
            page.project = projects[page.url]
            page.metadata["published_name"] = page.project
    return pages, {"attempted": len(seen), "sitemaps": sitemap_count, "robots_status": status,
                   "projects": sorted(set(projects.values())), "failures": failures[:45]}


def website_client() -> httpx2.AsyncClient:
    tls = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    if ca_file := os.getenv("YA_KNOWLEDGE_CA_FILE"):
        try:
            tls.load_verify_locations(cafile=ca_file)
        except (OSError, ssl.SSLError):
            raise CrawlError("The configured website CA bundle could not be loaded") from None
    return httpx2.AsyncClient(verify=tls, follow_redirects=False, trust_env=False, timeout=8,
                              limits=httpx2.Limits(max_connections=4, max_keepalive_connections=0))
