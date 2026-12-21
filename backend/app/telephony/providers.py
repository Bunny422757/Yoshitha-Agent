from base64 import b64encode
from hashlib import sha256
from hmac import compare_digest, digest
import re
from urllib.parse import parse_qsl, unquote, urlsplit
from uuid import UUID
from xml.etree.ElementTree import Element, SubElement, tostring

import httpx2

from app.providers import CallReceipt, MockTelephony

E164 = re.compile(r"\+[1-9][0-9]{7,14}\Z", re.ASCII)
SYNTHETIC = re.compile(r"\+120255501[0-9]{2}\Z", re.ASCII)


class ProviderError(Exception):
    pass


class MockTelephonyProvider(MockTelephony):
    async def request_call(self, destination: str, job_id: UUID) -> CallReceipt:
        if not SYNTHETIC.fullmatch(destination):
            raise ProviderError("Only reserved fictional telephone numbers can be simulated")
        return await super().request_call(destination, job_id)

    async def end_call(self, reference: str) -> None:
        if not reference.startswith("mock-"):
            raise ProviderError("Invalid simulated reference")


def callback_signature(url, fields, nonce, token, signature, *, media=False):
    if not nonce or len(nonce) > 120 or not signature or len(signature) > 512:
        return False
    if media:
        parts = urlsplit(url)
        pairs = sorted(parse_qsl(parts.query, keep_blank_values=True, max_num_fields=20))
        if len({key for key, _ in pairs}) != len(pairs):
            return False
        url = f"{parts.scheme}://{parts.netloc}{unquote(parts.path)}"
        if pairs:
            url += "?" + "&".join(f"{key}={value}" for key, value in pairs)
    state = url + ("." + "".join(key + value for key, value in sorted(fields.items())) if fields else "")
    expected = b64encode(digest(token.encode(), f"{state}.{nonce}".encode(), "sha256"))
    return any(compare_digest(part.strip().encode(), expected) for part in signature.split(","))


async def claim_nonce(redis, namespace, account_id, nonce):
    fingerprint = sha256(f"{account_id}:{nonce}".encode()).hexdigest()
    return bool(await redis.set(f"{namespace}:plivo:nonce:{fingerprint}", "1", ex=86400, nx=True))


async def verified_callback(headers, body, expected_url, account, token, redis, namespace, *, media=False):
    """Authenticate a callback before exposing its bounded fields to lifecycle mapping."""
    nonce = headers.get("x-plivo-signature-v3-nonce", "")
    signature = headers.get("x-plivo-signature-v3", "")
    if len(body) > 8192 or media and body:
        raise ProviderError("Callback payload exceeds its limit")
    try:
        fields = parse_qsl(body.decode("utf-8"), keep_blank_values=True, strict_parsing=True, max_num_fields=40)
        if len(fields) != len(dict(fields)):
            raise ValueError("Duplicate callback field")
        fields = dict(fields)
        if not callback_signature(expected_url, fields, nonce, token, signature, media=media):
            raise ValueError("Invalid callback signature")
    except (UnicodeError, ValueError):
        raise ProviderError("Callback authentication failed") from None
    if not await claim_nonce(redis, namespace, account, nonce):
        raise ProviderError("Callback nonce was already accepted")
    return fields


class PlivoTelephonyProvider:
    """HTTP contract adapter. The running Phase 4 service never creates an enabled instance."""

    def __init__(self, client, auth_id, auth_token, caller_id, webhook_base, *, enabled=False, timeout=120):
        self.client = client
        self.account = auth_id
        self.auth = httpx2.BasicAuth(auth_id, auth_token)
        self.caller_id, self.webhook_base = caller_id, webhook_base.rstrip("/")
        self.enabled, self.timeout = enabled, timeout

    def _authorize(self):
        url = urlsplit(self.webhook_base)
        if not self.enabled:
            raise ProviderError("Plivo activation is disabled")
        if (not re.fullmatch(r"[A-Za-z0-9]{6,48}", self.account) or not E164.fullmatch(self.caller_id)
                or url.scheme != "https" or not url.hostname or url.username or url.query or url.fragment):
            raise ProviderError("Plivo activation configuration is incomplete")

    async def request_call(self, destination, job_id):
        self._authorize()
        if not E164.fullmatch(destination):
            raise ProviderError("Invalid destination")
        base = f"{self.webhook_base}/api/v1/telephony/plivo/{job_id}"
        payload = {"from": self.caller_id[1:], "to": destination[1:], "answer_url": base + "/answer", "answer_method": "POST",
                   "ring_url": base + "/ring", "ring_method": "POST", "hangup_url": base + "/hangup",
                   "hangup_method": "POST", "time_limit": self.timeout}
        try:
            response = await self.client.post(f"https://api.plivo.com/v1/Account/{self.account}/Call/",
                                              json=payload, auth=self.auth, timeout=8, follow_redirects=False)
        except httpx2.HTTPError:
            raise ProviderError("Plivo dispatch status is unknown; reconcile before any retry") from None
        if response.status_code not in {200, 201, 202}:
            raise ProviderError(f"Plivo did not accept the request (HTTP {response.status_code})")
        try:
            reference = str(UUID(response.json()["request_uuid"]))
        except (ValueError, TypeError, KeyError):
            raise ProviderError("Plivo returned an unrecognized call receipt") from None
        return CallReceipt(reference, False)

    async def end_call(self, reference):
        self._authorize()
        try:
            call_uuid = UUID(reference)
            response = await self.client.delete(f"https://api.plivo.com/v1/Account/{self.account}/Call/{call_uuid}/",
                                                auth=self.auth, timeout=8, follow_redirects=False)
        except (ValueError, httpx2.HTTPError):
            raise ProviderError("Plivo could not confirm hangup") from None
        if response.status_code not in {200, 204, 404}:
            raise ProviderError(f"Plivo rejected hangup (HTTP {response.status_code})")


def stream_xml(url, seconds):
    parsed = urlsplit(url)
    if parsed.scheme != "wss" or not parsed.hostname or parsed.username or parsed.fragment:
        raise ValueError("A trusted WSS stream URL is required")
    response = Element("Response")
    node = SubElement(response, "Stream", bidirectional="true", keepCallAlive="true", audioTrack="inbound",
                      streamTimeout=str(seconds), contentType="audio/x-mulaw;rate=8000")
    node.text = url
    return tostring(response, encoding="unicode")
