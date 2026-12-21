from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, timedelta, timezone

STATES = ("created", "queued", "initiated", "ringing", "answered", "connected", "in_progress",
          "on_hold", "transferring", "completed", "unanswered", "busy", "rejected", "cancelled", "failed")
TERMINAL = frozenset(STATES[9:])
GRAPH = {
    "created": {"queued", "cancelled", "failed"},
    "queued": {"initiated", "cancelled", "failed"},
    "initiated": {"ringing", "answered", "busy", "unanswered", "rejected", "failed", "cancelled"},
    "ringing": {"answered", "busy", "unanswered", "rejected", "failed", "cancelled"},
    "answered": {"connected", "completed", "failed", "cancelled"},
    "connected": {"in_progress", "completed", "failed", "cancelled"},
    "in_progress": {"on_hold", "transferring", "completed", "failed", "cancelled"},
    "on_hold": {"in_progress", "completed", "failed", "cancelled"},
    "transferring": {"in_progress", "completed", "failed", "cancelled"},
}
ACTIONS = {"interested", "not_interested", "qualified_lead", "callback_requested", "site_visit_requested",
           "human_assistance_requested", "information_unavailable", "wrong_number", "do_not_contact"}
HANDOFF = {"callback_requested", "site_visit_requested", "human_assistance_requested"}
INDIA = timezone(timedelta(hours=5, minutes=30), "IST")
PURPOSE = {"service": "property_enquiry", "promotional": "real_estate_marketing"}


def now():
    return datetime.now(timezone.utc)


def permitted(at, start, end):
    return start <= at.astimezone(INDIA).hour < end


def valid_transition(previous, state):
    return state in GRAPH.get(previous, ())


@dataclass(frozen=True)
class Quote:
    seconds: int
    billed_seconds: int
    phone: Decimal
    media: Decimal
    infrastructure: Decimal
    charges: Decimal
    speech: Decimal

    @property
    def total(self):
        return sum((self.phone, self.media, self.infrastructure, self.charges, self.speech), Decimal())


def money(value):
    return value.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)


def quote(config, seconds, speech=Decimal(), simulated_billed_seconds=None):
    pulse = config.pulse_seconds
    billed = simulated_billed_seconds if simulated_billed_seconds is not None else ((seconds + pulse - 1) // pulse) * pulse
    return Quote(seconds, billed, money(config.phone_inr_per_minute * billed / 60),
                 money(config.media_inr_per_minute * seconds / 60),
                 money(config.infrastructure_inr_per_minute * seconds / 60),
                 money(config.connection_fee_inr if seconds else Decimal()), money(speech))
