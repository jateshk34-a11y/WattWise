from typing import Any
from uuid import UUID, uuid4
from pydantic import BaseModel, ConfigDict, Field, field_validator


class BillCalculationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    units_consumed_kwh: float = Field(ge=0, allow_inf_nan=False)
    per_unit_rate: float = Field(ge=0, allow_inf_nan=False)
    fixed_charges: float = Field(ge=0, allow_inf_nan=False)
    taxes: float = Field(ge=0, allow_inf_nan=False)
    adjustments: float = Field(allow_inf_nan=False)


class ConfirmedField(BaseModel):
    value: Any = None
    verification_status: str


class SaveBillRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: ConfirmedField | None = None
    billing_month: ConfirmedField
    units_consumed_kwh: ConfirmedField
    electricity_charges: ConfirmedField | None = None
    fixed_charges: ConfirmedField | None = None
    taxes: ConfirmedField | None = None
    adjustments: ConfirmedField | None = None
    total_payable: ConfirmedField | None = None
    connection_id: int | None = Field(default=None, gt=0)
    extra_fields: dict[str, ConfirmedField] = Field(default_factory=dict)


class ConnectionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    connection_name: str = Field(min_length=1, max_length=100)
    consumer_number: str | None = Field(default=None, min_length=3, max_length=120)
    account_number: str | None = Field(default=None, max_length=120)
    contract_number: str | None = Field(default=None, max_length=120)
    identifiers: list[dict[str, str]] = Field(default_factory=list, max_length=20)


class ConnectionUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    connection_name: str | None = Field(default=None, min_length=1, max_length=100)
    consumer_number: str | None = Field(default=None, min_length=3, max_length=120)
    account_number: str | None = Field(default=None, max_length=120)
    contract_number: str | None = Field(default=None, max_length=120)


class ConnectionDeleteRequest(BaseModel):
    confirmed: bool


class ConnectionAssignmentRequest(BaseModel):
    connection_id: int = Field(gt=0)


class CompareRequest(BaseModel):
    previous_bill_id: int = Field(gt=0)
    current_bill_id: int = Field(gt=0)
    connection_id: int | None = Field(default=None, gt=0)


class EstimateRequest(BaseModel):
    per_unit_rate: float = Field(ge=0, allow_inf_nan=False)
    fixed_charges: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    taxes: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    adjustments: float | None = Field(default=None, allow_inf_nan=False)


class AssistantMessage(BaseModel):
    role: str
    content: str
    is_error: bool = False


class AssistantRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4_000)
    thread_id: UUID = Field(default_factory=uuid4)
    conversation_history: list[AssistantMessage] = Field(default_factory=list, max_length=20)
    confirmed_bill: dict[str, Any] | None = None
    calculation_result: dict[str, Any] | None = None
    confirmed_bill_consent: bool = False
    calculation_result_consent: bool = False
    historical_context: dict[str, Any] | None = None
    historical_context_consent: bool = False
    connection_id: int | None = Field(default=None, gt=0)

    @field_validator("question")
    @classmethod
    def require_nonblank_question(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Enter a question for WattWise.")
        return value

    @field_validator("thread_id")
    @classmethod
    def require_random_thread_id(cls, value: UUID) -> UUID:
        if value.version != 4:
            raise ValueError("Conversation thread ID must be a UUID version 4.")
        return value


class AssistantResponse(BaseModel):
    answer: str
    selected_agent: str | None
    executed_tools: list[str]
    workflow_status: str
    thread_id: UUID
    error: str | None = None

