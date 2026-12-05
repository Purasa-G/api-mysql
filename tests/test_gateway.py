from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread
from uuid import uuid4

from fastapi.testclient import TestClient

from app import relay, schemas
from app.db import engine, one, run
from app.main import app
from test_integration import account, balance, check, new_user, recharge


@contextmanager
def local_upstream():
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, payload, self.headers.get("Authorization")))
            if payload.get("temperature") == 0:
                self.send_error(429)
                return
            if self.path == "/v1/responses":
                usage = {"input_tokens": 7, "output_tokens": 3, "total_tokens": 10}
                result = {"id": "resp_upstream", "object": "response", "model": "upstream-model",
                          "output": [], "status": "completed", "usage": usage}
                events = [("response.completed", {"type": "response.completed", "response": result})]
            else:
                usage = {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10}
                message = {"role": "assistant", "content": "Forwarded over HTTP"}
                result = {"id": "chatcmpl-upstream", "object": "chat.completion", "model": "upstream-model",
                          "choices": [{"index": 0, "message": message, "finish_reason": "stop"}], "usage": usage}
                chunk = {"id": result["id"], "object": "chat.completion.chunk", "model": result["model"]}
                events = [(None, {**chunk, "choices": [{"index": 0, "delta": message}]}),
                          (None, {**chunk, "choices": [], "usage": usage})]
            if payload.get("temperature") == 1:
                result.pop("usage")
            if payload["stream"]:
                body = "".join((f"event: {kind}\n" if kind else "") + f"data: {json.dumps(value)}\n\n"
                               for kind, value in events)
                if self.path != "/v1/responses":
                    body += "data: [DONE]\n\n"
                content_type = "text/event-stream"
            else:
                body = json.dumps(result)
                content_type = "application/json"
            encoded = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/v1", requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def setup_live_model(monkeypatch, base_url):
    profile = "integration-" + uuid4().hex[:12]
    monkeypatch.setenv("RELAY_UPSTREAMS", json.dumps({profile: {
        "base_url": base_url, "api_key_env": "RELAY_UPSTREAM_KEY_TEST",
        "protocols": ["chat", "responses"], "chat_limit_field": "max_completion_tokens",
    }}))
    monkeypatch.setenv("RELAY_UPSTREAM_KEY_TEST", "local-test-bearer")
    user, identity = new_user()
    channel, _ = account("channel")
    finance, _ = account("finance")
    recharge(user, finance, "20")
    model_id = check(channel.post("/admin/models", json={"code": profile, "name": "HTTP integration"}), 201)["id"]
    route = {"code": profile, "name": "HTTP integration", "endpoint": f"relay://{profile}"}
    channel_id = check(channel.post("/admin/channels", json=route), 201)["id"]
    check(channel.put(f"/admin/channels/{channel_id}/models/{model_id}", json={"upstream_model": "upstream-model"}))
    check(finance.post("/admin/prices", json={
        "group_id": identity["group_id"], "model_id": model_id, "input_price": "0.01",
        "output_price": "0.02", "multiplier": "1",
    }), 201)
    key = check(user.post("/me/keys", json={"name": "integration", "credit_limit": "20", "model_ids": [model_id]}), 201)
    return user, profile, {"Authorization": f"Bearer {key['api_key']}"}


def test_gateway_http_forwarding_and_metering(monkeypatch):
    with local_upstream() as (base_url, requests):
        user, model, auth = setup_live_model(monkeypatch, base_url)
        api = TestClient(app)
        models = check(api.get("/v1/models", headers=auth))
        assert [item["id"] for item in models["data"]] == [model]
        assert model in api.get("/model-plaza").text
        payload = {"model": model, "messages": [{"role": "user", "content": "test"}], "max_tokens": 20}
        headers = {**auth, "X-Request-ID": "live-chat"}
        result = check(api.post("/v1/chat/completions", headers=headers, json=payload))
        assert result["id"] == "chatcmpl-upstream"
        assert result["model"] == model
        assert result["choices"][0]["message"]["content"] == "Forwarded over HTTP"
        assert result["charge"] == "0.1300"
        assert api.post("/v1/chat/completions", headers=headers, json=payload).status_code == 409
        assert len(requests) == 1
        path, body, authorization = requests[0]
        assert (path, authorization) == ("/v1/chat/completions", "Bearer local-test-bearer")
        assert body["model"] == "upstream-model"
        assert body["max_completion_tokens"] == 20
        assert balance(user)["balance"] == "19.8700"

        stream = api.post("/chat/completions", headers=auth, json={
            **payload, "stream": True, "stream_options": {"include_usage": True},
        })
        assert stream.status_code == 200
        assert "Forwarded over HTTP" in stream.text
        assert '"prompt_tokens":7' in stream.text
        assert "upstream-model" not in stream.text
        assert stream.text.endswith("data: [DONE]\n\n")
        assert check(user.get("/me/usage/" + stream.headers["X-Request-ID"]))["charge"] == "0.1300"

        response_payload = {"model": model, "input": "test", "max_output_tokens": 20}
        response = check(api.post("/v1/responses", headers=auth, json=response_payload))
        assert response["model"] == model and response["usage"]["output_tokens"] == 3
        response_stream = api.post("/v1/responses", headers=auth, json={**response_payload, "stream": True})
        assert "event: response.completed" in response_stream.text
        assert requests[-1][1]["store"] is False
        assert balance(user)["balance"] == "19.4800"
        assert balance(user)["reserved"] == "0.0000"


def test_gateway_releases_rejected_and_reviews_unknown_usage(monkeypatch):
    with local_upstream() as (base_url, _):
        user, model, auth = setup_live_model(monkeypatch, base_url)
        api = TestClient(app)
        payload = {"model": model, "messages": [{"role": "user", "content": "test"}], "max_tokens": 20}
        rejected = api.post("/v1/chat/completions", headers=auth, json={**payload, "temperature": 0})
        assert rejected.status_code == 429
        assert rejected.json()["status"] == "failed"
        assert balance(user)["reserved"] == "0.0000"
        unknown = api.post("/v1/chat/completions", headers=auth, json={**payload, "temperature": 1})
        assert unknown.status_code == 502
        assert unknown.json()["error"]["code"] == "usage_missing"
        assert unknown.json()["status"] == "review"
        assert balance(user)["balance"] == "20.0000"

        request_id = uuid4().hex
        request, _, _ = relay.reserve(auth["Authorization"].split()[1], request_id, schemas.Completion(**payload), None)
        relay.begin_upstream(request["id"])
        assert relay.settle(request["id"])["status"] == "dispatching"
        with engine.begin() as conn:
            run(conn, "UPDATE upstream_dispatches SET expires_at=UTC_TIMESTAMP(6) WHERE request_pk=:id", id=request["id"])
        relay.recover_pending(0)
        with engine.connect() as conn:
            recovered = one(conn, "SELECT status,error_code FROM api_requests WHERE id=:id", id=request["id"])
        assert recovered == {"status": "review", "error_code": "upstream_interrupted"}
