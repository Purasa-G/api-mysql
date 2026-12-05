from contextlib import aclosing
from datetime import datetime, timezone
from decimal import Decimal
import json
import re
from time import time
from typing import Annotated
from uuid import uuid4

import httpx
from anyio import CancelScope, fail_after
from fastapi import APIRouter, Header, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool

from app import queries, relay, schemas, upstream
from app.errors import RuleError

router = APIRouter(tags=["模型网关"])
REQUEST_NUMBER = re.compile(r"[A-Za-z0-9_-]{1,80}\Z")
Authorization = Annotated[str | None, Header()]
RequestId = Annotated[str | None, Header()]
TRANSPORT_ERRORS = (httpx.HTTPError, TimeoutError, upstream.UpstreamError)


def bearer(authorization):
    scheme, _, secret = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not secret or len(secret) > 100:
        raise RuleError(401, "invalid_api_key", "通过 Authorization: Bearer 提供 API Key")
    return secret


def headers(request_id):
    return {"Cache-Control": "no-store", "X-Request-ID": request_id}


def json_response(body, request_id, status=200):
    return JSONResponse(jsonable_encoder(body, custom_encoder=relay_serializers), status_code=status,
                        headers=headers(request_id))


relay_serializers = {
    Decimal: str,
    datetime: lambda value: value.replace(tzinfo=timezone.utc).isoformat() if value.tzinfo is None else value.isoformat(),
}


def error_body(record):
    if record["status"] == "review":
        message = "上游结果或用量待核对，请在控制台查看调用记录"
    elif record["error_code"] == "upstream_rate_limited":
        message = "上游暂时限流"
    else:
        message = "上游调用失败，预占额度已释放"
    return {"message": message, "type": "upstream_error", "code": record["error_code"]}


def failure_response(record, *, legacy=False):
    code = record.get("error_code")
    if code == "upstream_rate_limited":
        status = 429
    elif legacy and record["status"] != "failed":
        return json_response(record, record["request_id"], 202)
    else:
        status = 502
    return json_response({**record, "error": error_body(record)}, record["request_id"], status)


def event_frame(body, event=None):
    prefix = f"event: {event}\n" if event else ""
    return f"{prefix}data: {json.dumps(body, ensure_ascii=False, separators=(',', ':'), allow_nan=False)}\n\n"


def event_response(body, request_id):
    return ClosingStreamingResponse(body, media_type="text/event-stream",
                                    headers={**headers(request_id), "X-Accel-Buffering": "no"})


class ClosingStreamingResponse(StreamingResponse):
    async def stream_response(self, send):
        async with aclosing(self.body_iterator):
            await super().stream_response(send)


def mock_body(protocol, model, record):
    incoming, outgoing = record["input_tokens"], record["output_tokens"]
    request_id = record["request_id"]
    content = "模拟上游已完成请求。"
    if protocol == "responses":
        return {
            "id": f"resp_{request_id}", "object": "response", "created_at": int(time()),
            "status": "completed", "model": model, "output": [
                {"id": f"msg_{request_id}", "type": "message", "role": "assistant", "status": "completed",
                 "content": [{"type": "output_text", "text": content, "annotations": []}]},
            ],
            "usage": {"input_tokens": incoming, "output_tokens": outgoing, "total_tokens": incoming + outgoing},
        }
    return {
        **record, "id": f"chatcmpl-{request_id}", "object": "chat.completion", "created": int(time()), "model": model,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": incoming, "completion_tokens": outgoing, "total_tokens": incoming + outgoing},
    }


async def mock_events(protocol, body, include_usage):
    if protocol == "responses":
        pending = {**body, "status": "in_progress", "output": [], "usage": None}
        item = body["output"][0]
        part = item["content"][0]
        events = (
            ("response.created", {"response": pending}),
            ("response.output_item.added", {"output_index": 0, "item": {**item, "status": "in_progress", "content": []}}),
            ("response.content_part.added", {"output_index": 0, "content_index": 0, "item_id": item["id"],
                                             "part": {**part, "text": ""}}),
            ("response.output_text.delta", {"output_index": 0, "content_index": 0, "item_id": item["id"],
                                            "delta": part["text"], "logprobs": []}),
            ("response.output_text.done", {"output_index": 0, "content_index": 0, "item_id": item["id"],
                                           "text": part["text"], "logprobs": []}),
            ("response.content_part.done", {"output_index": 0, "content_index": 0, "item_id": item["id"], "part": part}),
            ("response.output_item.done", {"output_index": 0, "item": item}),
            ("response.completed", {"response": body}),
        )
        for index, (kind, data) in enumerate(events):
            yield event_frame({"type": kind, "sequence_number": index, **data}, kind)
        return
    chunk = {key: body[key] for key in ("id", "model", "created")}
    chunk["object"] = "chat.completion.chunk"
    message = body["choices"][0]["message"]
    yield event_frame({**chunk, "choices": [{"index": 0, "delta": message, "finish_reason": None}]})
    yield event_frame({**chunk, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
    if include_usage:
        yield event_frame({**chunk, "choices": [], "usage": body["usage"]})
    yield "data: [DONE]\n\n"


def upstream_body(protocol, payload, record):
    body = payload.model_dump(mode="json", exclude_none=True)
    body["model"] = record["upstream_model"]
    if protocol == "chat":
        body.pop("max_tokens")
        body.pop("max_completion_tokens", None)
        body.pop("stream_options", None)
        profile = record["profile"]
        limit = "max_completion_tokens" if payload.max_completion_tokens is not None else profile.chat_limit_field
        body[limit] = payload.output_limit
        if payload.stream:
            body["stream_options"] = {"include_usage": True}
    return body


async def upstream_events(protocol, payload, record, body):
    request_id = record["request_id"]
    outcome = upstream.Outcome("unknown", error_code="upstream_stream_interrupted")
    terminal = None
    usage_frame = None
    include_usage = protocol == "chat" and payload.stream_options and payload.stream_options.include_usage
    await run_in_threadpool(relay.begin_upstream, record["id"])
    try:
        with fail_after(upstream.TIMEOUT):
            async with upstream.request(record["profile"], protocol, body) as reply:
                if not reply.headers.get("content-type", "").lower().startswith("text/event-stream"):
                    raise upstream.UpstreamError("upstream_invalid_response")
                async for kind, data in upstream.events(reply):
                    if protocol == "chat" and data == b"[DONE]":
                        if outcome.status != "success":
                            outcome = upstream.Outcome("success")
                        terminal = "data: [DONE]\n\n"
                        break
                    value = upstream.decode(data)
                    if protocol == "chat":
                        value["model"] = payload.model
                        counts = upstream.usage_of(value, protocol)
                        if counts is not None:
                            outcome = upstream.Outcome("success", counts)
                            if include_usage:
                                usage_frame = event_frame(value)
                            if not value.get("choices"):
                                continue
                            value.pop("usage", None)
                        yield event_frame(value)
                    else:
                        kind = kind or value.get("type")
                        if not isinstance(kind, str) or not upstream.EVENT_NAME.fullmatch(kind):
                            raise upstream.UpstreamError("upstream_invalid_response")
                        result = value.get("response")
                        if isinstance(result, dict):
                            result["model"] = payload.model
                        if kind in {"response.completed", "response.incomplete"} and isinstance(result, dict):
                            outcome = upstream.Outcome("success", upstream.usage_of(result, protocol))
                            terminal = event_frame(value, kind)
                            break
                        if kind in {"error", "response.failed"}:
                            raise upstream.UpstreamError("upstream_generation_failed")
                        yield event_frame(value, kind)
    except TRANSPORT_ERRORS as exc:
        if outcome.usage is None:
            outcome = upstream.transport_failure(exc)
    finally:
        with CancelScope(shield=True):
            settled = await run_in_threadpool(relay.finish_upstream, record["id"], outcome)
    if settled["status"] != "settled":
        error = error_body(settled)
        if protocol == "responses":
            yield event_frame({"type": "error", **error, "request_id": request_id}, "error")
        else:
            yield event_frame({"error": error, "request_id": request_id})
    elif usage_frame is not None:
        yield usage_frame
    if settled["status"] == "settled" and terminal:
        yield terminal
    elif protocol == "chat":
        yield "data: [DONE]\n\n"


async def upstream_result(protocol, payload, record, body, *, legacy):
    outcome = upstream.Outcome("unknown", error_code="upstream_connection_lost")
    value = None
    try:
        with fail_after(upstream.TIMEOUT):
            async with upstream.request(record["profile"], protocol, body) as reply:
                value = await upstream.json_reply(reply)
                valid = isinstance(value.get("choices"), list) and value["choices"] if protocol == "chat" else (
                    isinstance(value.get("output"), list) and value.get("status") in {"completed", "incomplete"}
                )
                if not valid:
                    raise upstream.UpstreamError("upstream_invalid_response")
                outcome = upstream.Outcome("success", upstream.usage_of(value, protocol))
    except TRANSPORT_ERRORS as exc:
        outcome = upstream.transport_failure(exc)
    finally:
        with CancelScope(shield=True):
            settled = await run_in_threadpool(relay.finish_upstream, record["id"], outcome)
    if settled["status"] != "settled":
        return failure_response(settled, legacy=legacy)
    value["model"] = payload.model
    if legacy:
        value.update({key: item for key, item in settled.items() if key != "id"})
        value.update(request_pk=settled["id"], replayed=False)
    return json_response(value, record["request_id"])


async def generate(protocol, request, payload, authorization, request_number):
    secret = bearer(authorization)
    legacy = protocol == "chat" and request_number is not None
    request_id = uuid4().hex if request_number is None else request_number
    if REQUEST_NUMBER.fullmatch(request_id) is None:
        raise RuleError(422, "invalid_request_id", "X-Request-ID 仅允许 1 至 80 位英数字、横线或下划线")
    address = request.client.host if request.client else None
    record, created, incoming = await run_in_threadpool(relay.reserve, secret, request_id, payload, address, protocol)
    if record["dispatch_mode"] == "mock":
        result = await run_in_threadpool(relay.complete_mock, record, created, incoming, payload.output_limit)
        if result["status"] != "settled":
            return failure_response(result, legacy=legacy)
        reply = mock_body(protocol, payload.model, result)
        if payload.stream:
            include_usage = protocol == "chat" and payload.stream_options and payload.stream_options.include_usage
            return event_response(mock_events(protocol, reply, include_usage), request_id)
        if legacy:
            reply["id"] = result["id"]
        return json_response(reply, request_id)
    if not created:
        error = {"message": "该请求编号已经使用，请在控制台查看结算状态", "type": "invalid_request_error",
                 "code": "request_already_submitted"}
        return json_response({**relay.record_view(record), "error": error}, request_id, 409)
    body = upstream_body(protocol, payload, record)
    if payload.stream:
        return event_response(upstream_events(protocol, payload, record, body), request_id)
    await run_in_threadpool(relay.begin_upstream, record["id"])
    return await upstream_result(protocol, payload, record, body, legacy=legacy)


@router.get("/models", include_in_schema=False)
@router.get("/v1/models")
def models(authorization: Authorization = None):
    model_codes = queries.key_model_codes(bearer(authorization))
    return JSONResponse({"object": "list", "data": [
        {"id": code, "object": "model", "created": 0, "owned_by": "relay"} for code in model_codes
    ]}, headers={"Cache-Control": "no-store"})


@router.post("/chat/completions", include_in_schema=False)
@router.post("/v1/chat/completions")
async def completion(request: Request, data: schemas.Completion, authorization: Authorization = None,
                     x_request_id: RequestId = None):
    return await generate("chat", request, data, authorization, x_request_id)


@router.post("/responses", include_in_schema=False)
@router.post("/v1/responses")
async def responses(request: Request, data: schemas.ResponseCreate, authorization: Authorization = None,
                    x_request_id: RequestId = None):
    return await generate("responses", request, data, authorization, x_request_id)
