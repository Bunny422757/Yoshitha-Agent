import asyncio
import json
from collections.abc import AsyncIterator, Sequence
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx2

from app.providers import Language, Message, ProviderUsage
from app.voice.config import VoiceSettings
from app.voice.errors import ProviderFailure

MAX_RESPONSE_BYTES = 256 * 1024
MAX_RETRY_WAIT_SECONDS = 2


def _retry_after(value: str | None) -> float | None:
    if not value:
        return None
    if value.isascii() and value.isdigit():
        return float(value) if len(value) < 8 else float("inf")
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is not None:
            return max(0, (date - datetime.now(timezone.utc)).total_seconds())
    except (ValueError, TypeError, OverflowError):
        pass
    return None


def _check_response(response: httpx2.Response) -> None:
    status = response.status_code
    if status in {401, 403}:
        raise ProviderFailure(reason="coforge_auth")
    if status == 429:
        delay = _retry_after(response.headers.get("retry-after"))
        raise ProviderFailure(retryable=delay is None or delay <= MAX_RETRY_WAIT_SECONDS,
                              retry_after=delay, reason="coforge_rate_limit", local_fallback=True)
    if status == 408 or status >= 500:
        # A gateway timeout or server error cannot establish whether inference already ran.
        raise ProviderFailure(reason="coforge_upstream", local_fallback=True)
    if status in {400, 404, 422}:
        raise ProviderFailure(reason="coforge_request")
    if not response.is_success:
        raise ProviderFailure(reason="coforge_protocol")
    media_type = response.headers.get("content-type", "").partition(";")[0].strip().lower()
    if media_type == "text/event-stream":
        raise ProviderFailure(reason="coforge_streaming")
    if not (media_type == "application/json" or (media_type.startswith("application/") and media_type.endswith("+json"))):
        raise ProviderFailure(reason="coforge_schema")


def _at_pointer(payload, pointer: str):
    for part in pointer[1:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(payload, dict):
            payload = payload.get(part)
        elif isinstance(payload, list) and part.isascii() and part.isdigit() and len(part) <= 8:
            index = int(part)
            payload = payload[index] if index < len(payload) else None
        else:
            return None
    return payload


class CoforgeChat:
    """Reads the configured Coforge JSON contract, yielding one completed text result."""

    def __init__(self, config: VoiceSettings, client: httpx2.AsyncClient):
        self.config, self.client = config, client

    def _messages(self, messages: Sequence[Message], language: Language) -> list[dict[str, str]]:
        if not any(item.role == "user" for item in messages):
            raise ProviderFailure(reason="coforge_request")
        if self.config.coforge_message_mode == "chat":
            return [{"role": item.role, "content": item.text} for item in messages]
        transcript = json.dumps({
            "instructions": [item.text for item in messages if item.role == "system"],
            "response_language": language,
            "conversation": [{"role": item.role, "content": item.text} for item in messages if item.role != "system"],
        }, ensure_ascii=False, separators=(",", ":"))
        return [{"role": "user", "content": transcript}]

    async def generate(self, messages: Sequence[Message], language: Language) -> AsyncIterator[str | ProviderUsage]:
        config = self.config
        if not (config.coforge_key and config.coforge_url and config.coforge_model and config.coforge_text_pointer):
            raise ProviderFailure(reason="coforge_request")
        body = {"model": config.coforge_model, "messages": self._messages(messages, language),
                config.coforge_token_limit_field: config.coforge_max_tokens}
        if config.coforge_temperature is not None:
            body["temperature"] = config.coforge_temperature
        if config.coforge_top_p is not None:
            body["top_p"] = config.coforge_top_p
        headers = {"X-API-KEY": config.coforge_key.get_secret_value(), "Accept": "application/json"}
        try:
            request = self.client.build_request("POST", config.coforge_url, json=body, headers=headers,
                                                timeout=config.coforge_timeout_seconds)
            # Reuse connections without forwarding any gateway session cookies between conversations.
            request.headers.pop("cookie", None)
            async with asyncio.timeout(config.coforge_timeout_seconds):
                response = await self.client.send(request, stream=True, auth=None, follow_redirects=False)
                try:
                    _check_response(response)
                    data = bytearray()
                    async for chunk in response.aiter_bytes(chunk_size=8192):
                        data.extend(chunk)
                        if len(data) > MAX_RESPONSE_BYTES:
                            raise ProviderFailure(reason="coforge_schema")
                finally:
                    await response.aclose()
            result = json.loads(data)
        except (httpx2.ConnectTimeout, httpx2.PoolTimeout, httpx2.ConnectError):
            raise ProviderFailure(retryable=True, reason="coforge_connect", local_fallback=True) from None
        except (TimeoutError, httpx2.TimeoutException):
            raise ProviderFailure(reason="coforge_timeout", local_fallback=True) from None
        except httpx2.TransportError:
            raise ProviderFailure(reason="coforge_transport", local_fallback=True) from None
        except (ValueError, RecursionError, httpx2.DecodingError):
            raise ProviderFailure(reason="coforge_schema") from None
        text = _at_pointer(result, config.coforge_text_pointer)
        if not isinstance(text, str) or not text.strip():
            raise ProviderFailure(reason="coforge_schema")
        yield text
        if config.coforge_input_tokens_pointer and config.coforge_output_tokens_pointer:
            input_tokens = _at_pointer(result, config.coforge_input_tokens_pointer)
            output_tokens = _at_pointer(result, config.coforge_output_tokens_pointer)
            if type(input_tokens) is int and type(output_tokens) is int and min(input_tokens, output_tokens) >= 0:
                yield ProviderUsage(input_tokens=input_tokens, output_tokens=output_tokens)
