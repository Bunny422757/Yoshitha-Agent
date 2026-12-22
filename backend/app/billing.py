from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from app.models import CallSession
from app.security import Admin, DB, require_origin
from app.telephony.lifecycle import INDIA, now
from app.telephony.models import TelephoneCall

router = APIRouter(prefix="/api/v1/billing")
SALE_RATE = Decimal("2")
PENNY = Decimal("0.01")


class CostScenario(BaseModel):
    model_config = ConfigDict(extra="forbid")
    attempts: int = Field(default=1000, ge=1, le=1_000_000)
    answer_rate: Decimal = Field(default=Decimal("0.65"), gt=0, le=1, decimal_places=4)
    connected_seconds: int = Field(default=60, ge=1, le=3600)
    pulse_seconds: int = Field(default=30, ge=1, le=60)
    stt_seconds_per_minute: Decimal = Field(default=Decimal(25), ge=0, le=60)
    tts_characters_per_minute: int = Field(default=240, ge=0, le=10000)
    llm_input_per_minute: int = Field(default=400, ge=0, le=100000)
    llm_output_per_minute: int = Field(default=20, ge=0, le=10000)
    stt_rate: Decimal = Field(default=Decimal("0.539"), ge=0, le=100)
    tts_rate: Decimal = Field(default=Decimal("2"), ge=0, le=1000)
    llm_input_rate: Decimal = Field(default=Decimal("10"), ge=0, le=10000)
    llm_output_rate: Decimal = Field(default=Decimal("25"), ge=0, le=10000)
    carrier_rate: Decimal = Field(default=Decimal("0.38"), ge=0, le=100)
    media_rate: Decimal = Field(default=Decimal(0), ge=0, le=100)
    infrastructure_rate: Decimal = Field(default=Decimal("0.10"), ge=0, le=100)
    storage_and_monitoring_rate: Decimal = Field(default=Decimal(0), ge=0, le=100)
    failed_attempt_fee: Decimal = Field(default=Decimal(0), ge=0, le=100)
    provider_overage_ratio: Decimal = Field(default=Decimal(0), ge=0, le=2)
    monthly_number_rental: Decimal = Field(default=Decimal("200"), ge=0, le=100000)
    tax_rate: Decimal = Field(default=Decimal("0.18"), ge=0, le=1)


def money(value):
    return str(value.quantize(PENNY, rounding=ROUND_HALF_UP))


def project_cost(scenario):
    connected = scenario.attempts * scenario.answer_rate
    minutes = connected * scenario.connected_seconds / 60
    billed = (Decimal(scenario.connected_seconds) / scenario.pulse_seconds).to_integral_value(
        rounding=ROUND_CEILING) * scenario.pulse_seconds * connected / 60
    speech = minutes * (
        scenario.stt_seconds_per_minute * scenario.stt_rate / 60
        + scenario.tts_characters_per_minute * scenario.tts_rate / 1000
        + (scenario.llm_input_per_minute * scenario.llm_input_rate
           + scenario.llm_output_per_minute * scenario.llm_output_rate) / 1_000_000
    )
    carrier = billed * scenario.carrier_rate + minutes * scenario.media_rate
    unsuccessful = (scenario.attempts - connected) * scenario.failed_attempt_fee
    infrastructure = minutes * (scenario.infrastructure_rate + scenario.storage_and_monitoring_rate)
    retries = speech * scenario.provider_overage_ratio
    variable = speech + carrier + unsuccessful + infrastructure + retries
    cost_per_minute = variable / minutes
    return {
        "billable_minutes": money(billed), "connected_minutes": money(minutes), "revenue_inr": money(minutes * SALE_RATE),
        "selling_rate_inr": money(SALE_RATE), "speech_inr": money(speech), "carrier_inr": money(carrier),
        "retry_allowance_inr": money(retries), "unsuccessful_inr": money(unsuccessful),
        "variable_cost_per_minute_inr": money(cost_per_minute),
        "contribution_margin_percent": money(100 * (SALE_RATE - cost_per_minute) / SALE_RATE),
        "all_in_cost_per_minute_inr": money((variable + scenario.monthly_number_rental) * (1 + scenario.tax_rate) / minutes),
        "meets_variable_cost_target": cost_per_minute <= Decimal("1.50"),
    }


@router.post("/project", dependencies=[Depends(require_origin)])
async def projection(data: CostScenario, actor: Admin):
    return project_cost(data)


@router.get("/summary")
async def summary(db: DB, actor: Admin):
    today = now().astimezone(INDIA).replace(hour=0, minute=0, second=0, microsecond=0)
    month = today.replace(day=1)
    source = TelephoneCall
    metrics = (await db.execute(select(
        func.count(source.started_at),
        func.count(source.connected_at),
        func.coalesce(func.sum(CallSession.connected_seconds), 0),
        func.coalesce(func.sum(source.billed_seconds), 0),
        func.coalesce(func.sum(source.cost_inr), 0),
        func.coalesce(func.sum(source.cost_inr).filter(source.created_at >= today), 0),
        func.coalesce(func.sum(source.reserve_inr), 0),
    ).join(CallSession, (CallSession.organization_id == source.organization_id) & (CallSession.id == source.session_id))
      .where(source.organization_id == actor.organization_id, source.created_at >= month))).one()
    attempts, connected, seconds, billed, estimated, daily, reserved = metrics
    return {"period_start": month, "attempted": attempts, "connected": connected, "connected_seconds": seconds,
            "billed_seconds": billed, "estimated_month_inr": money(estimated), "estimated_today_inr": money(daily),
            "reserved_inr": money(reserved), "actual_inr": "0.00", "mode": "simulation",
            "estimated_cost_per_minute_inr": money(estimated * 60 / seconds) if seconds else None}
