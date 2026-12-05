from contextlib import asynccontextmanager
from dataclasses import dataclass, field
import json
import os
import re
from urllib.parse import urlsplit

import httpx

TIMEOUT = 90
MAX_REPLY_BYTES = 2 * 1024 * 1024
PROTOCOLS = ("chat", "responses")
PATHS = {"chat": "/chat/completions", "responses": "/responses"}
PROFILE_NAME = re.compile(r"[a-z0-9_-]{1,48}")
KEY_NAME = re.compile(r"RELAY_UPSTREAM_KEY_[A-Z0-9_]{1,64}")
EVENT_NAME = re.compile(r"[a-zA-Z0-9_.-]{1,80}")


@dataclass(frozen=True)
class Profile:
    base_url: str
    key: str = field(repr=False)
    protocols: tuple[str, ...] = ("chat",)
    chat_limit_field: str = "max_tokens"


@dataclass(frozen=True)
class Outcome:
    status: str
    usage: tuple[int, int] | None = None
    error_code: str | None = None


class UpstreamError(Exception):
    def __init__(self, code, *, rejected=False):
        self.outcome = Outcome("failure" if rejected else "unknown", error_code=code)


def profiles() -> dict[str, Profile]:
    try:
        config = json.loads(os.getenv("RELAY_UPSTREAMS", "{}"))
    except ValueError:
        return {}
    if not isinstance(config, dict):
        return {}
    result = {}
    for name, entry in config.items():
        if PROFILE_NAME.fullmatch(name) is None or not isinstance(entry, dict):
            continue
        base = entry.get("base_url")
        key_name = entry.get("api_key_env")
        protocols = entry.get("protocols", ["chat"])
        limit_field = entry.get("chat_limit_field", "max_tokens")
        if not isinstance(base, str) or not isinstance(protocols, list) or not protocols:
            continue
        if any(protocol not in PROTOCOLS for protocol in protocols) or limit_field not in (
            "max_tokens", "max_completion_tokens"
        ):
            continue
        try:
            url = urlsplit(base)
            is_loopback = url.hostname in {"127.0.0.1", "::1", "localhost"}
            port = url.port
        except ValueError:
            continue
        if (
            not url.hostname or url.username is not None or url.password is not None
            or url.query or url.fragment or any(char.isspace() for char in base)
            or "\\" in base or (port is not None and port < 1)
            or (url.scheme != "https" and not (url.scheme == "http" and is_loopback))
        ):
            continue
        key = os.getenv(key_name, "") if isinstance(key_name, str) and KEY_NAME.fullmatch(key_name) else ""
        if key_name is not None and (not key or any(ord(char) < 33 or ord(char) > 126 for char in key)):
            continue
        if not is_loopback and not key:
            continue
        result[name] = Profile(base.rstrip("/"), key, tuple(protocols), limit_field)
    return result


def route_protocols(endpoint, configured):
    if endpoint.startswith("mock://"):
        return PROTOCOLS
    profile = configured.get(endpoint.removeprefix("relay://"))
    return profile.protocols if endpoint.startswith("relay://") and profile else ()


@asynccontextmanager
async def request(profile, protocol, body):
    headers = {"Accept": "text/event-stream" if body.get("stream") else "application/json"}
    if profile.key:
        headers["Authorization"] = f"Bearer {profile.key}"
    async with httpx.AsyncClient(timeout=httpx.Timeout(40, connect=8), trust_env=False) as client:
        async with client.stream("POST", profile.base_url + PATHS[protocol], json=body, headers=headers) as reply:
            if not reply.is_success:
                if reply.status_code == 429:
                    raise UpstreamError("upstream_rate_limited", rejected=True)
                raise UpstreamError("upstream_rejected" if reply.is_client_error else "upstream_unavailable",
                                    rejected=reply.is_client_error)
            yield reply


def decode(data):
    try:
        value = json.loads(data)
        json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, RecursionError) as exc:
        raise UpstreamError("upstream_invalid_response") from exc
    if not isinstance(value, dict) or value.get("error"):
        raise UpstreamError("upstream_invalid_response")
    return value


async def json_reply(reply):
    body = bytearray()
    async for part in reply.aiter_bytes():
        body.extend(part)
        if len(body) > MAX_REPLY_BYTES:
            raise UpstreamError("upstream_response_too_large")
    return decode(body)


async def events(reply):
    line_buffer = bytearray()
    data_lines = []
    event = None
    event_size = 0
    async for part in reply.aiter_bytes():
        line_buffer.extend(part)
        start = 0
        while (end := line_buffer.find(b"\n", start)) != -1:
            line = line_buffer[start:end].rstrip(b"\r")
            start = end + 1
            event_size += len(line)
            if event_size > MAX_REPLY_BYTES:
                raise UpstreamError("upstream_response_too_large")
            if not line:
                if data_lines:
                    yield event, b"\n".join(data_lines)
                event, data_lines, event_size = None, [], 0
            elif line.startswith(b"data:"):
                data_lines.append(line[5:].lstrip(b" "))
            elif line.startswith(b"event:"):
                name = line[6:].strip().decode("ascii", errors="ignore")
                event = name if EVENT_NAME.fullmatch(name) else None
        del line_buffer[:start]
        if len(line_buffer) + event_size > MAX_REPLY_BYTES:
            raise UpstreamError("upstream_response_too_large")


def usage_of(body, protocol):
    usage = body.get("usage")
    if not isinstance(usage, dict):
        return None
    names = ("prompt_tokens", "completion_tokens") if protocol == "chat" else ("input_tokens", "output_tokens")
    counts = tuple(usage.get(name) for name in names)
    if all(type(count) is int and 0 <= count <= 2**32 - 1 for count in counts):
        return counts
    return None


def transport_failure(exc):
    if isinstance(exc, UpstreamError):
        return exc.outcome
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)):
        return Outcome("failure", error_code="upstream_connect_failed")
    if isinstance(exc, (TimeoutError, httpx.TimeoutException)):
        return Outcome("unknown", error_code="upstream_timeout")
    return Outcome("unknown", error_code="upstream_connection_lost")
