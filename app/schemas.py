from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

Code = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=48, pattern=r"^[a-z0-9][a-z0-9_-]+$")]
ModelCode = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=64, pattern=r"^[a-z0-9][a-z0-9._-]+$")]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
Id = Annotated[int, Field(gt=0)]
Credit = Annotated[Decimal, Field(gt=0, max_digits=20, decimal_places=4)]
Delta = Annotated[Decimal, Field(max_digits=20, decimal_places=4)]
Price = Annotated[Decimal, Field(ge=0, max_digits=20, decimal_places=8)]
Multiplier = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=6)]
Password = Annotated[str, StringConstraints(min_length=8, max_length=128)]


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Registration(Payload):
    username: Code
    email: Annotated[str, StringConstraints(strip_whitespace=True, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")]
    password: Password
    nickname: Title


class Login(Payload):
    username: Code
    password: Password


class ProfileUpdate(Payload):
    nickname: Title
    phone: Annotated[str, StringConstraints(strip_whitespace=True, max_length=32)] | None = None


class KeyCreate(Payload):
    name: Title
    credit_limit: Credit
    model_ids: Annotated[list[Id], Field(min_length=1, max_length=50)]
    valid_days: Annotated[int, Field(ge=1, le=365)] = 30


class KeyChange(Payload):
    status: Literal["disabled"]
    reason: Reason = "用户主动停用"


class Amount(Payload):
    amount: Credit


class Redeem(Payload):
    code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=12, max_length=100)]


class OrderDecision(Payload):
    decision: Literal["approved", "rejected"]
    reason: Reason


class Adjustment(Payload):
    event_id: Annotated[str, StringConstraints(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]
    delta: Delta
    reason: Reason

    @field_validator("delta")
    @classmethod
    def nonzero(cls, value):
        if not value:
            raise ValueError("调账金额不能为零")
        return value


class Action(Payload):
    reason: Reason


class ResolveReview(Action):
    action: Literal["charge", "release"]
    amount: Annotated[Decimal, Field(ge=0, max_digits=20, decimal_places=4)] | None = None

    @model_validator(mode="after")
    def validate_amount(self):
        if (self.action == "charge") != (self.amount is not None):
            raise ValueError("扣费时填写金额，释放时金额留空")
        return self


class UserChange(Action):
    status: Literal["active", "restricted", "banned"] | None = None
    role_id: Id | None = None
    group_id: Id | None = None


class GroupChange(Action):
    active: bool
    max_balance: Annotated[Decimal, Field(ge=0, max_digits=20, decimal_places=4)]


class ModelSave(Payload):
    code: ModelCode
    name: Title
    kind: Literal["chat", "embedding", "image"] = "chat"
    context_length: Annotated[int, Field(ge=1, le=1000000)] = 8192
    active: bool = True


class ChannelSave(Payload):
    code: Code
    name: Title
    provider: Title = "mock"
    endpoint: Annotated[str, StringConstraints(strip_whitespace=True, max_length=255, pattern=r"^(mock|relay)://[a-z0-9_-]+$")]
    secret_ref: Annotated[str, StringConstraints(max_length=100, pattern=r"^[A-Z][A-Z0-9_]*$")] | None = None
    priority: Annotated[int, Field(ge=0, le=1000000)] = 100
    quota_hint: Annotated[Decimal, Field(ge=0, max_digits=20, decimal_places=4)] | None = None
    status: Literal["enabled", "disabled", "faulted"] = "enabled"
    scenario: Literal["success", "failure", "timeout", "missing_usage", "overrun"] = "success"


class MappingSave(Payload):
    upstream_model: Title
    active: bool = True


class PublishPrice(Payload):
    group_id: Id
    model_id: Id
    allowed: bool = True
    input_price: Price
    output_price: Price
    multiplier: Multiplier


class Message(Payload):
    role: Literal["system", "developer", "user", "assistant"]
    content: Annotated[str, StringConstraints(min_length=1, max_length=8192)]


TokenLimit = Annotated[int, Field(ge=1, le=4096)]


class Generation(Payload):
    model: ModelCode
    stream: bool = False
    temperature: Annotated[float, Field(ge=0, le=2)] | None = None
    top_p: Annotated[float, Field(ge=0, le=1)] | None = None


class StreamOptions(Payload):
    include_usage: bool = False


class Completion(Generation):
    messages: Annotated[list[Message], Field(min_length=1, max_length=24)]
    max_tokens: TokenLimit = 200
    max_completion_tokens: TokenLimit | None = None
    stream_options: StreamOptions | None = None

    @model_validator(mode="after")
    def valid_options(self):
        if self.max_completion_tokens is not None and "max_tokens" in self.model_fields_set:
            raise ValueError("max_tokens 和 max_completion_tokens 只能填写一个")
        if self.stream_options is not None and not self.stream:
            raise ValueError("stream_options 需要启用 stream")
        return self

    @property
    def output_limit(self):
        return self.max_completion_tokens or self.max_tokens

    def input_texts(self):
        return [message.content for message in self.messages]


class TextPart(Payload):
    type: Literal["input_text"]
    text: Annotated[str, StringConstraints(min_length=1, max_length=8192)]


class ResponseMessage(Payload):
    type: Literal["message"] = "message"
    role: Literal["system", "developer", "user", "assistant"]
    content: Annotated[str, StringConstraints(min_length=1, max_length=8192)] | Annotated[list[TextPart], Field(min_length=1, max_length=12)]


class ResponseCreate(Generation):
    input: Annotated[str, StringConstraints(min_length=1, max_length=32768)] | Annotated[list[ResponseMessage], Field(min_length=1, max_length=24)]
    instructions: Annotated[str, StringConstraints(max_length=8192)] | None = None
    max_output_tokens: Annotated[int, Field(ge=16, le=4096)] = 200
    store: Literal[False] = False

    @property
    def output_limit(self):
        return self.max_output_tokens

    def input_texts(self):
        texts = [self.instructions] if self.instructions else []
        if isinstance(self.input, str):
            return [*texts, self.input]
        for message in self.input:
            if isinstance(message.content, str):
                texts.append(message.content)
            else:
                texts.extend(part.text for part in message.content)
        return texts
