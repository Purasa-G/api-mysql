import asyncio
from contextlib import asynccontextmanager, suppress
from datetime import date, datetime, timezone
from decimal import Decimal
import logging
import os
import re
import secrets
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, Path, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from app import accounts, admin, credits, queries, relay, schemas
from app.db import engine, one
from app.errors import RuleError
from app.security import new_session_token
from app.settings import ROOT, setting

log = logging.getLogger(__name__)
REQUEST_NUMBER = re.compile(r"[A-Za-z0-9_-]{1,80}\Z")
PosId = Annotated[int, Path(gt=0)]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0, le=1000000)]
CallStatus = Literal["reserved", "dispatching", "review", "settled", "failed"]


async def recovery_worker():
    interval = int(os.getenv("RECOVERY_INTERVAL_SECONDS", "60"))
    age = int(os.getenv("RECOVERY_AFTER_SECONDS", "60"))
    while True:
        try:
            await asyncio.to_thread(relay.recover_pending, age)
        except Exception:
            log.exception("调用恢复任务失败")
        await asyncio.sleep(interval)


@asynccontextmanager
async def lifespan(_app):
    job = asyncio.create_task(recovery_worker())
    try:
        yield
    finally:
        job.cancel()
        with suppress(asyncio.CancelledError):
            await job
        engine.dispose()


app = FastAPI(title="AI 中转站用户信息管理系统", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    SessionMiddleware, secret_key=setting("SESSION_SECRET"), same_site="strict",
    https_only=os.getenv("COOKIE_SECURE", "false").lower() == "true",
    max_age=3600 * 8,
)
app.mount("/static", StaticFiles(directory=ROOT / "app/static"), name="static")
templates = Jinja2Templates(directory=ROOT / "app/templates")


def response(data, status=200):
    return JSONResponse(
        jsonable_encoder(data, custom_encoder={
            Decimal: str,
            datetime: lambda value: value.replace(tzinfo=timezone.utc).isoformat() if value.tzinfo is None else value.isoformat(),
        }),
        status_code=status,
        headers={"Cache-Control": "no-store"},
    )


@app.exception_handler(RuleError)
def rule_error(_request, exc):
    return response({"error": {"code": exc.code, "message": exc.message}}, exc.status)


@app.exception_handler(RequestValidationError)
def validation_error(_request, exc):
    fields = [{"field": ".".join(str(part) for part in e["loc"]), "message": e["msg"]} for e in exc.errors()]
    return response({"error": {"code": "validation_error", "message": "输入校验失败", "fields": fields}}, 422)


def enforce_origin(request):
    origin = request.headers.get("origin")
    if origin and origin != f"{request.url.scheme}://{request.url.netloc}":
        raise RuleError(403, "origin_rejected", "请求来源无效")


def signed_in(request: Request):
    user_id = request.session.get("user_id")
    user = accounts.profile(user_id) if user_id else None
    if not user or user["status"] == "banned":
        raise RuleError(401, "login_required", "请登录后继续")
    if request.method not in {"GET", "HEAD"}:
        enforce_origin(request)
        supplied = request.headers.get("X-CSRF-Token", "").encode()
        expected = request.session.get("csrf", "").encode()
        if not expected or not secrets.compare_digest(supplied, expected):
            raise RuleError(403, "csrf_failed", "会话校验失败，请刷新页面")
    return user


User = Annotated[dict, Depends(signed_in)]


def permissions(*roles):
    def check(user: User):
        if user["role"] not in roles or user["status"] != "active":
            raise RuleError(403, "permission_denied", "当前账号没有此操作的权限")
        return user

    return Depends(check)


ChannelAdmin = Annotated[dict, permissions("channel_admin")]
Finance = Annotated[dict, permissions("finance")]
SysAdmin = Annotated[dict, permissions("sysadmin")]
Reporting = Annotated[dict, permissions("channel_admin", "finance", "sysadmin")]
BillingOrSystem = Annotated[dict, permissions("finance", "sysadmin")]


@app.get("/", include_in_schema=False)
def home(request: Request):
    result = templates.TemplateResponse(request=request, name="index.html")
    result.headers["Cache-Control"] = "no-store"
    result.headers["X-Content-Type-Options"] = "nosniff"
    result.headers["X-Frame-Options"] = "DENY"
    result.headers["Content-Security-Policy"] = (
        "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    )
    return result


@app.get("/health")
def health():
    with engine.connect() as conn:
        state = one(conn, "SELECT VERSION() AS version,DATABASE() AS database_name")
    if not state["version"].startswith("8.4."):
        return response({"status": "misconfigured", "message": "本项目要求 MySQL 8.4"}, 503)
    return response({"status": "ok", "mysql": state["version"], "database": state["database_name"]})


@app.post("/auth/register")
def register(request: Request, data: schemas.Registration):
    enforce_origin(request)
    return response(accounts.register(data), 201)


@app.post("/auth/login")
def login(request: Request, data: schemas.Login):
    enforce_origin(request)
    user = accounts.login(data)
    request.session.clear()
    request.session.update(user_id=user["id"], csrf=new_session_token())
    return response({"user": user, "csrf": request.session["csrf"]})


@app.get("/auth/session")
def session(user: User, request: Request):
    return response({"user": user, "csrf": request.session.get("csrf")})


@app.delete("/auth/session")
def end_session(_user: User, request: Request):
    request.session.clear()
    return response({"status": "cleared"})


@app.get("/me")
def profile(user: User):
    return response(user)


@app.patch("/me")
def update_profile(user: User, data: schemas.ProfileUpdate):
    return response(accounts.update_profile(user["id"], data))


@app.get("/me/wallet")
def wallet(user: User):
    return response(queries.wallet(user["id"]))


@app.get("/me/models")
def models(user: User):
    return response(queries.user_models(user))


@app.get("/me/keys")
def keys(user: User):
    return response(queries.keys(user["id"]))


@app.post("/me/keys")
def issue(user: User, data: schemas.KeyCreate):
    return response(accounts.issue_key(user["id"], data), 201)


@app.patch("/me/keys/{key_id}")
def disable(user: User, key_id: PosId, data: schemas.KeyChange):
    return response(accounts.disable_key(user["id"], key_id, data.reason, owner=user["id"]))


@app.get("/me/recharge-orders")
def my_orders(user: User, limit: Limit = 100, offset: Offset = 0):
    return response(queries.recharge_orders(user["id"], limit, offset))


@app.post("/me/recharge-orders")
def new_order(user: User, data: schemas.Amount):
    return response(credits.create_order(user["id"], data.amount), 201)


@app.post("/me/redemptions")
def redeem_code(user: User, data: schemas.Redeem):
    return response(credits.redeem(user["id"], data.code))


@app.get("/me/ledger")
def my_ledger(user: User, limit: Limit = 100, offset: Offset = 0):
    return response(queries.ledger(user["id"], limit, offset))


@app.get("/me/usage")
def my_usage(user: User, key_id: int | None = None, channel_id: int | None = None,
             model_id: int | None = None, status: CallStatus | None = None,
             start: date | None = None, end: date | None = None, limit: Limit = 100, offset: Offset = 0):
    return response(queries.usage(user_id=user["id"], key_id=key_id, channel_id=channel_id,
                                 model_id=model_id, status=status, start=start, end=end, limit=limit, offset=offset))


@app.get("/me/usage/{request_id}")
def my_request(user: User, request_id: str):
    return response(queries.usage_detail(user["id"], request_id))


@app.post("/v1/chat/completions")
def completion(request: Request, data: schemas.Completion,
               authorization: Annotated[str | None, Header()] = None,
               x_request_id: Annotated[str | None, Header()] = None):
    scheme, _, secret = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not secret or len(secret) > 100:
        raise RuleError(401, "invalid_api_key", "通过 Authorization: Bearer 提供 API Key")
    if not x_request_id or REQUEST_NUMBER.fullmatch(x_request_id) is None:
        raise RuleError(422, "invalid_request_id", "X-Request-ID 仅允许 1 至 80 位英数字、横线或下划线")
    record = relay.complete(secret, x_request_id, data, request.client.host if request.client else None)
    result = {**record, "model": data.model}
    if record["status"] == "settled":
        result["choices"] = [{"index": 0, "message": {"role": "assistant", "content": "模拟上游已完成请求。"},
                              "finish_reason": "stop"}]
        counts = (record["input_tokens"], record["output_tokens"])
        if all(count is not None for count in counts):
            result["usage"] = {"prompt_tokens": counts[0], "completion_tokens": counts[1], "total_tokens": sum(counts)}
        return response(result)
    if record["status"] == "failed":
        return response({**result, "error": {"code": record["error_code"], "message": "调用未完成，预占已释放"}}, 502)
    return response(result, 202)


@app.get("/admin/catalog")
def catalog(_user: ChannelAdmin):
    return response(queries.catalog())


@app.post("/admin/models")
def new_model(user: ChannelAdmin, data: schemas.ModelSave):
    return response(admin.save_model(user["id"], data), 201)


@app.put("/admin/models/{model_id}")
def change_model(user: ChannelAdmin, model_id: PosId, data: schemas.ModelSave):
    return response(admin.save_model(user["id"], data, model_id))


@app.post("/admin/channels")
def new_channel(user: ChannelAdmin, data: schemas.ChannelSave):
    return response(admin.save_channel(user["id"], data), 201)


@app.put("/admin/channels/{channel_id}")
def change_channel(user: ChannelAdmin, channel_id: PosId, data: schemas.ChannelSave):
    return response(admin.save_channel(user["id"], data, channel_id))


@app.put("/admin/channels/{channel_id}/models/{model_id}")
def mapping(user: ChannelAdmin, channel_id: PosId, model_id: PosId, data: schemas.MappingSave):
    return response(admin.save_mapping(user["id"], channel_id, model_id, data))


@app.get("/admin/prices")
def prices(_user: Finance):
    return response(queries.groups_and_models())


@app.post("/admin/prices")
def publish(user: Finance, data: schemas.PublishPrice):
    return response(admin.publish_price(user["id"], data), 201)


@app.get("/admin/recharge-orders")
def orders(_user: Finance, limit: Limit = 100, offset: Offset = 0):
    return response(queries.recharge_orders(limit=limit, offset=offset))


@app.post("/admin/recharge-orders/{order_id}/decision")
def decision(user: Finance, order_id: PosId, data: schemas.OrderDecision):
    return response(credits.decide_order(user["id"], order_id, data))


@app.post("/admin/redeem-codes")
def issue_code(user: Finance, data: schemas.Amount):
    return response(credits.create_code(user["id"], data.amount), 201)


@app.post("/admin/users/{user_id}/adjustments")
def adjustment(user: Finance, user_id: PosId, data: schemas.Adjustment):
    return response(credits.adjust(user["id"], user_id, data))


@app.post("/admin/usage/{request_pk}/refund")
def refund(user: Finance, request_pk: PosId, data: schemas.Action):
    return response(credits.refund(user["id"], request_pk, data.reason))


@app.post("/admin/usage/{request_pk}/resolve")
def resolve(user: Finance, request_pk: PosId, data: schemas.ResolveReview):
    return response(relay.settle(request_pk, manual=data, actor=user["id"]))


@app.get("/admin/usage")
def all_usage(user: Reporting, user_id: int | None = None, key_id: int | None = None,
              channel_id: int | None = None, model_id: int | None = None, status: CallStatus | None = None,
              start: date | None = None, end: date | None = None, limit: Limit = 100, offset: Offset = 0):
    if user["role"] == "channel_admin" and (user_id is not None or key_id is not None):
        raise RuleError(403, "permission_denied", "渠道角色只可查看渠道维度指标")
    data = queries.usage(user_id=user_id, key_id=key_id, channel_id=channel_id, model_id=model_id, status=status,
                         start=start, end=end, limit=limit, offset=offset, show_ip=user["role"] == "sysadmin")
    if user["role"] == "channel_admin":
        for row in data:
            for key in ("user_id", "key_id", "request_id", "charge", "reserve_amount"):
                row.pop(key)
    return response(data)


@app.get("/admin/reports")
def reports(user: Reporting, user_id: int | None = None, key_id: int | None = None,
            channel_id: int | None = None, model_id: int | None = None, status: CallStatus | None = None,
            start: date | None = None, end: date | None = None):
    if user["role"] == "channel_admin" and (user_id is not None or key_id is not None):
        raise RuleError(403, "permission_denied", "渠道角色只可查看渠道维度指标")
    data = queries.report(user_id=user_id, key_id=key_id, channel_id=channel_id, model_id=model_id,
                          status=status, start=start, end=end)
    if user["role"] == "channel_admin":
        data["totals"].pop("net_charge")
        for row in [data["totals"], *data["channels"]]:
            row.pop("gross_charge")
    return response(data)


@app.get("/admin/ledger")
def all_ledger(_user: BillingOrSystem, user_id: int | None = None, limit: Limit = 100, offset: Offset = 0):
    return response(queries.ledger(user_id, limit, offset))


@app.get("/admin/users")
def all_users(_user: SysAdmin, limit: Limit = 100, offset: Offset = 0):
    return response(queries.users(limit, offset))


@app.patch("/admin/users/{user_id}")
def change_user(user: SysAdmin, user_id: PosId, data: schemas.UserChange):
    return response(admin.save_user(user["id"], user_id, data))


@app.patch("/admin/groups/{group_id}")
def change_group(user: SysAdmin, group_id: PosId, data: schemas.GroupChange):
    return response(admin.save_group(user["id"], group_id, data))


@app.patch("/admin/keys/{key_id}")
def admin_disable(user: SysAdmin, key_id: PosId, data: schemas.KeyChange):
    return response(accounts.disable_key(user["id"], key_id, data.reason))


@app.get("/admin/audit")
def audit_logs(_user: SysAdmin, limit: Limit = 100, offset: Offset = 0):
    return response(queries.operation_logs(limit, offset))
