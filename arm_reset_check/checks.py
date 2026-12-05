from datetime import date, timedelta
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from .calc import (
    clamp, derive_bounds, first_due_ok, loan_bounds, money_text, payment, pick_index, rate_text, round_eighth,
)
from .model import (
    PAYMENT_TOLERANCE, PRE_2015, RATE_TOLERANCE, ZERO, Change, ChangeResult, Finding, InputError, Loan,
)

SUPERVISORY = "margin plus index not rounded to the nearest 1/8 (CFPB Supervisory Highlights Issue 30)"


class Sink:
    def __init__(self, path: str, loan: Loan, change: Change) -> None:
        self.path = path
        self.loan = loan
        self.change = change
        self.findings: List[Finding] = []
        self.figures: List[Tuple[str, str]] = []

    def add(self, check: str, severity: str, message: str) -> None:
        self.findings.append(Finding(self.path, self.loan.id, self.change.day.isoformat(), check, severity, message))


def near(left: Optional[Decimal], right: Decimal, tolerance: Decimal) -> bool:
    return left is not None and abs(left - right) <= tolerance


def window_text(low: date, high: date) -> str:
    return "%s to %s" % (low.isoformat(), high.isoformat())


def check_notice(out: Sink, name: str, sent: Optional[date], low: date, high: date, due: date) -> None:
    if sent is None:
        out.add("notice-timing", "error", "required %s notice is missing; window is %s" % (name, window_text(low, high)))
    elif not low <= sent <= high:
        out.add("notice-timing", "error", "%s notice sent %s is %d days before the first new payment; window is %s" % (name, sent.isoformat(), (due - sent).days, window_text(low, high)))


def notice_checks(out: Sink, first: bool, new_payment: Decimal) -> None:
    loan, change = out.loan, out.change
    if loan.term <= 12:
        out.add("notice-timing", "info", "no notices are required for a term of 12 months or less")
        return
    due = change.due
    sent = change.notices
    if first:
        early = (due - loan.consummation).days <= 210
        if early:
            wanted = "20(d) notice must be dated at consummation, %s: the first new payment is %d days after consummation" % (loan.consummation.isoformat(), (due - loan.consummation).days)
            if sent is None:
                out.add("notice-timing", "info", wanted)
            elif sent.d_sent is None:
                out.add("notice-timing", "error", "required " + wanted)
            elif sent.d_sent != loan.consummation:
                out.add("notice-timing", "error", wanted)
        else:
            low, high = due - timedelta(days=240), due - timedelta(days=210)
            if sent is None:
                out.add("notice-timing", "info", "20(d) window is %s" % window_text(low, high))
            else:
                check_notice(out, "20(d)", sent.d_sent, low, high, due)
    if new_payment == change.prior_payment:
        out.add("notice-timing", "info", "no 20(c) notice is required: the payment did not change")
        return
    if first and (due - loan.consummation).days <= 210 and not loan.estimate:
        out.add("notice-timing", "info", "no 20(c) notice is required for the first change: it is within 210 days of consummation and the 20(d) rate was not an estimate")
        return
    frequent = loan.interval <= 2 or (loan.origination < PRE_2015 and loan.lookback < 45)
    if loan.interval == 2:
        out.add("notice-timing", "warning", "an adjustment interval of 2 months is treated as every 60 days or more frequently (declared convention)")
    if loan.origination >= PRE_2015 and loan.lookback < 45:
        out.add("notice-timing", "info", "index may not be known before the 60-day minimum")
    low, high = due - timedelta(days=120), due - timedelta(days=25 if frequent else 60)
    if sent is None:
        out.add("notice-timing", "info", "20(c) window is %s" % window_text(low, high))
    else:
        check_notice(out, "20(c)", sent.c_sent, low, high, due)


def check_change(path: str, table: Dict[date, Decimal], loan: Loan, number: int) -> ChangeResult:
    change = loan.changes[number]
    out = Sink(path, loan, change)
    first = number == 0
    lookback = change.day - timedelta(days=loan.lookback)
    picked = pick_index(table, lookback)
    if picked is None:
        raise InputError("loan %s: no index_table entry on or before %s (lookback date for %s)" % (loan.id, lookback.isoformat(), change.day.isoformat()))
    index_day, value = picked
    index = max(ZERO, value)
    stated = change.stated
    if stated.index_date is not None and stated.index_date > lookback:
        out.add("index-lookback", "error", "stated index_date %s is after the lookback date %s: index from after the lookback date" % (stated.index_date.isoformat(), lookback.isoformat()))
    if stated.index is not None and not near(stated.index, index, RATE_TOLERANCE):
        out.add("index-lookback", "error", "stated index %s differs from expected %s (table date %s, lookback date %s)" % (rate_text(stated.index), rate_text(index), index_day.isoformat(), lookback.isoformat()))
    raw = loan.margin + index
    rounded, tie = round_eighth(raw, loan.tie)
    if tie:
        out.add("rate-calc", "warning", "margin plus index %s is exactly between two eighths; the note is silent on ties and tie_rule %s was used (the Selling Guide rounds down for the fully indexed rate)" % (rate_text(raw), loan.tie))
    bounds = derive_bounds(loan, first, loan.initial if first else change.prior_rate)
    if bounds.low > bounds.high:
        raise InputError(
            "loan %s: contradictory rate bounds for %s: %s %s exceeds %s %s"
            % (loan.id, change.day.isoformat(), bounds.low_name, rate_text(bounds.low), bounds.high_name, rate_text(bounds.high))
        )
    rate = clamp(rounded, bounds)
    if first:
        for name, wanted in loan_bounds(loan).items():
            if name in loan.bounds and not near(loan.bounds[name], wanted, RATE_TOLERANCE):
                out.add("rate-calc", "error", "stated_bounds.%s %s differs from derived %s" % (name, rate_text(loan.bounds[name]), rate_text(wanted)))
    if stated.rate is not None and not near(stated.rate, rate, RATE_TOLERANCE):
        hint = ""
        if near(stated.rate, raw, RATE_TOLERANCE):
            hint = "; " + SUPERVISORY
        elif near(stated.rate, rounded, RATE_TOLERANCE) and rounded != rate:
            hint = "; %s skipped" % (bounds.high_name if rounded > bounds.high else bounds.low_name)
        out.add("rate-calc", "error", "stated rate %s differs from expected %s (margin %s + index %s = %s, rounded %s, bounds %s to %s)%s" % (rate_text(stated.rate), rate_text(rate), rate_text(loan.margin), rate_text(index), rate_text(raw), rate_text(rounded), rate_text(bounds.low), rate_text(bounds.high), hint))
    new_payment = payment(change.balance, rate, change.months)
    if stated.payment is not None and not near(stated.payment, new_payment, PAYMENT_TOLERANCE):
        unrounded = payment(change.balance, clamp(raw, bounds), change.months)
        hint = "; payment computed at the unrounded rate" if near(stated.payment, unrounded, PAYMENT_TOLERANCE) else ""
        out.add("payment-recast", "error", "stated payment %s differs from expected %s (balance %s over %d months at %s)%s" % (money_text(stated.payment), money_text(new_payment), money_text(change.balance), change.months, rate_text(rate), hint))
    if not first_due_ok(change.day, change.due):
        out.add("payment-recast", "error", "first_adjusted_payment_due %s is not the first payment date after the change date %s" % (change.due.isoformat(), change.day.isoformat()))
    notice_checks(out, first, new_payment)
    out.figures = [("index_date", index_day.isoformat()), ("index", rate_text(index)), ("rate", rate_text(rate)), ("payment", money_text(new_payment))]
    return ChangeResult(out.findings, out.figures)
