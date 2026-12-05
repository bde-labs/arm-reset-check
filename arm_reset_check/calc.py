import calendar
from datetime import date
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Dict, List, NamedTuple, Optional, Tuple

from .model import CENT, D, EIGHTH, ZERO, InputError, Loan


class Bounds(NamedTuple):
    low: Decimal
    low_name: str
    high: Decimal
    high_name: str


def rate_text(value: Decimal) -> str:
    text = format(value.normalize(), "f") if value != ZERO else "0"
    whole, _, frac = text.partition(".")
    return whole + "." + (frac + "000")[:3] if len(frac) <= 3 else text


def money_text(value: Decimal) -> str:
    return format(value.quantize(CENT, rounding=ROUND_HALF_UP), "f")


def pick_index(table: Dict[date, Decimal], lookback: date) -> Optional[Tuple[date, Decimal]]:
    days = [d for d in table if d <= lookback]
    if not days:
        return None
    best = max(days)
    return best, table[best]


def round_eighth(raw: Decimal, tie: str) -> Tuple[Decimal, bool]:
    units = raw * EIGHTH
    low = units.to_integral_value(rounding=ROUND_FLOOR)
    frac = units - low
    is_tie = frac == D("0.5")
    if is_tie:
        count = low if tie == "down" else low + 1
    else:
        count = low + 1 if frac > D("0.5") else low
    return count / EIGHTH, is_tie


def derive_bounds(loan: Loan, first: bool, prior: Decimal) -> Bounds:
    life_max = loan.initial + loan.life_cap
    if first:
        lows = [("first-change cap", loan.initial - loan.first_cap), ("margin floor", loan.margin)]
        highs = [("first-change cap", loan.initial + loan.first_cap), ("lifetime cap", life_max)]
    else:
        lows = [("periodic cap", prior - loan.periodic_cap), ("margin floor", loan.margin)]
        highs = [("periodic cap", prior + loan.periodic_cap), ("lifetime cap", life_max)]
    low = max(lows, key=lambda pair: pair[1])
    high = min(highs, key=lambda pair: pair[1])
    return Bounds(low[1], low[0], high[1], high[0])


def loan_bounds(loan: Loan) -> Dict[str, Decimal]:
    first = derive_bounds(loan, True, loan.initial)
    return {
        "first_max": first.high, "first_min": first.low,
        "life_max": loan.initial + loan.life_cap, "life_min": loan.margin,
    }


def clamp(value: Decimal, bounds: Bounds) -> Decimal:
    if bounds.low > bounds.high:
        raise InputError(
            "contradictory rate bounds: %s %s exceeds %s %s"
            % (bounds.low_name, rate_text(bounds.low), bounds.high_name, rate_text(bounds.high))
        )
    return max(bounds.low, min(bounds.high, value))


def payment(balance: Decimal, rate: Decimal, months: int) -> Decimal:
    monthly = rate / 1200
    if monthly == ZERO:
        amount = balance / months
    else:
        amount = balance * monthly / (1 - (1 + monthly) ** -months)
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def first_due_ok(change: date, due: date) -> bool:
    year, month = (due.year, due.month - 1) if due.month > 1 else (due.year - 1, 12)
    previous = date(year, month, min(due.day, calendar.monthrange(year, month)[1]))
    return due > change and previous <= change
