from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .brokers.base import Broker
from .config import Settings


@dataclass
class IntradaySquareOffDecision:
    should_square_off: bool
    current_time: str
    square_off_time: str
    reason: str


def should_square_off_now(settings: Settings, now: datetime | None = None) -> IntradaySquareOffDecision:
    current = now or datetime.now()
    square_off_time = str(settings.risk.square_off_time)
    target = datetime.strptime(square_off_time, "%H:%M").time()
    if not settings.risk.intraday_only:
        return IntradaySquareOffDecision(False, current.strftime("%H:%M"), square_off_time, "intraday_only disabled")
    if settings.risk.allow_overnight_positions:
        return IntradaySquareOffDecision(False, current.strftime("%H:%M"), square_off_time, "overnight positions allowed")
    if current.time() < target:
        return IntradaySquareOffDecision(False, current.strftime("%H:%M"), square_off_time, "before square-off time")
    return IntradaySquareOffDecision(True, current.strftime("%H:%M"), square_off_time, "square-off window reached")


def intraday_square_off(settings: Settings, broker: Broker, segment: str = "NSE_FO", tag: str | None = None) -> dict:
    decision = should_square_off_now(settings)
    positions = broker.get_open_positions()
    if not decision.should_square_off:
        return {
            "action": "skip_square_off",
            "reason": decision.reason,
            "current_time": decision.current_time,
            "square_off_time": decision.square_off_time,
            "open_positions": len(positions),
        }
    if settings.risk.dry_run:
        return {
            "action": "dry_run_square_off",
            "reason": decision.reason,
            "current_time": decision.current_time,
            "square_off_time": decision.square_off_time,
            "open_positions": len(positions),
            "segment": segment,
            "tag": tag,
            "positions": positions,
        }
    response = broker.exit_open_positions(segment=segment, tag=tag)
    return {
        "action": "square_off_sent",
        "reason": decision.reason,
        "current_time": decision.current_time,
        "square_off_time": decision.square_off_time,
        "open_positions": len(positions),
        "segment": segment,
        "tag": tag,
        "response": response,
    }
