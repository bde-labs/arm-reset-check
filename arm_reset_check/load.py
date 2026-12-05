import json
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Tuple

from .calc import derive_bounds, rate_text
from .model import (
    MAX_CHANGES, MAX_INDEX_ROWS, MAX_LOANS, PLAN_CAPS, PLANS, TIE_RULES,
    Change, Document, InputError, Loan, Notices, Stated,
)

NUMBER_CHARS = "0123456789."
ID_CHARS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_."
LOAN_KEYS = (
    "id", "consummation_date", "origination_date", "term_months", "plan", "initial_rate", "margin", "lookback_days",
    "adjustment_interval_months", "tie_rule", "stated_bounds", "first_cap", "periodic_cap", "lifetime_cap",
    "rdz_d_estimate", "changes",
)
CHANGE_KEYS = (
    "change_date", "first_adjusted_payment_due", "balance_at_change", "remaining_months", "prior_rate", "prior_payment",
    "stated", "notices",
)
BOUND_KEYS = ("first_max", "first_min", "life_max", "life_min")


def number(value: Any, label: str, signed: bool = False) -> Decimal:
    text = value[1:] if signed and isinstance(value, str) and value.startswith("-") else value
    if not isinstance(text, str) or not text or any(c not in NUMBER_CHARS for c in text) or text.count(".") > 1 or len(text) > 18:
        raise InputError("%s must be a decimal string such as 6.625" % label)
    if isinstance(value, str) and value.startswith("-") and not signed:
        raise InputError("%s must not be negative" % label)
    try:
        return Decimal(str(value))
    except InvalidOperation:
        raise InputError("%s is not a number" % label)


def whole(value: Any, label: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise InputError("%s must be a whole number from %d to %d" % (label, low, high))
    return int(value)


def need(raw: Dict[str, Any], key: str) -> Any:
    if key not in raw:
        raise InputError("missing required key %s" % key)
    return raw[key]


def day_of(value: Any, label: str) -> date:
    if not isinstance(value, str) or len(value) != 10:
        raise InputError("%s must be an ISO date such as 2031-03-01" % label)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise InputError("%s is not a valid date" % label)


def only_keys(raw: Any, allowed: Tuple[str, ...], label: str) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        raise InputError("%s must be an object" % label)
    for key in raw:
        if key not in allowed:
            raise InputError("unknown key %s in %s" % (key, label))
    return raw


def parse_index(raw: Any) -> Dict[date, Decimal]:
    if not isinstance(raw, dict) or not 1 <= len(raw) <= MAX_INDEX_ROWS:
        raise InputError("index_table must map 1 to %d dates to values" % MAX_INDEX_ROWS)
    return {day_of(k, "index_table key"): number(v, "index_table value " + k, True) for k, v in raw.items()}


def parse_stated(raw: Any) -> Stated:
    stated = only_keys(raw, ("index_date", "index", "rate", "payment"), "stated")
    return Stated(
        day_of(stated["index_date"], "stated.index_date") if "index_date" in stated else None,
        number(stated["index"], "stated.index", True) if "index" in stated else None,
        number(stated["rate"], "stated.rate") if "rate" in stated else None,
        number(stated["payment"], "stated.payment") if "payment" in stated else None,
    )


def parse_notices(raw: Any) -> Notices:
    notices = only_keys(raw, ("d_sent", "c_sent"), "notices")
    return Notices(
        day_of(notices["d_sent"], "notices.d_sent") if "d_sent" in notices else None,
        day_of(notices["c_sent"], "notices.c_sent") if "c_sent" in notices else None,
    )


def parse_change(raw: Any, index: int) -> Change:
    row = only_keys(raw, CHANGE_KEYS, "changes[%d]" % index)
    return Change(
        day_of(need(row, "change_date"), "change_date"),
        day_of(need(row, "first_adjusted_payment_due"), "first_adjusted_payment_due"),
        number(need(row, "balance_at_change"), "balance_at_change"),
        whole(need(row, "remaining_months"), "remaining_months", 1, 720),
        number(need(row, "prior_rate"), "prior_rate"),
        number(need(row, "prior_payment"), "prior_payment"),
        parse_stated(row.get("stated", {})),
        parse_notices(row["notices"]) if "notices" in row else None,
    )


def parse_fields(raw: Dict[str, Any]) -> Loan:
    only_keys(raw, LOAN_KEYS, "loan")
    plan = need(raw, "plan")
    if plan not in PLANS:
        raise InputError("unknown plan %s (use %s)" % (plan, ", ".join(PLANS)))
    tie = need(raw, "tie_rule")
    if tie not in TIE_RULES:
        raise InputError("unknown tie_rule %s (use %s)" % (tie, ", ".join(TIE_RULES)))
    initial = number(need(raw, "initial_rate"), "initial_rate")
    margin = number(need(raw, "margin"), "margin")
    if plan == "custom":
        caps = (number(need(raw, "first_cap"), "first_cap"), number(need(raw, "periodic_cap"), "periodic_cap"), number(need(raw, "lifetime_cap"), "lifetime_cap"))
    else:
        caps = PLAN_CAPS[plan]
        for key in ("first_cap", "periodic_cap", "lifetime_cap"):
            if key in raw:
                raise InputError("%s is only for plan custom" % key)
    bounds_raw = only_keys(raw.get("stated_bounds", {}), BOUND_KEYS, "stated_bounds")
    estimate = raw.get("rdz_d_estimate", False)
    if not isinstance(estimate, bool):
        raise InputError("rdz_d_estimate must be true or false")
    rows = need(raw, "changes")
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_CHANGES:
        raise InputError("changes must hold 1 to %d changes" % MAX_CHANGES)
    changes = [parse_change(row, i) for i, row in enumerate(rows)]
    for before, after in zip(changes, changes[1:]):
        if after.day <= before.day:
            raise InputError("changes must be in increasing change_date order, starting with the first change")
    loan = Loan(
        str(raw["id"]), day_of(need(raw, "consummation_date"), "consummation_date"),
        day_of(need(raw, "origination_date"), "origination_date"), whole(need(raw, "term_months"), "term_months", 1, 720),
        str(plan), initial, margin, whole(raw.get("lookback_days", 45), "lookback_days", 1, 365),
        whole(raw.get("adjustment_interval_months", 6), "adjustment_interval_months", 1, 120), str(tie),
        caps[0], caps[1], caps[2], {k: number(v, "stated_bounds." + k) for k, v in bounds_raw.items()}, estimate, changes,
    )
    for number_index, item in enumerate(loan.changes):
        first = number_index == 0
        bounds = derive_bounds(loan, first, loan.initial if first else item.prior_rate)
        if bounds.low > bounds.high:
            raise InputError(
                "contradictory rate bounds for %s: %s %s exceeds %s %s"
                % (item.day.isoformat(), bounds.low_name, rate_text(bounds.low), bounds.high_name, rate_text(bounds.high))
            )
    return loan


def parse_loan(raw: Any, index: int) -> Loan:
    if not isinstance(raw, dict):
        raise InputError("loans[%d] must be an object" % index)
    name = raw.get("id")
    if not isinstance(name, str) or not 1 <= len(name) <= 40 or any(c not in ID_CHARS for c in name):
        raise InputError("loans[%d] needs an id of 1 to 40 letters, digits, dash, underscore or dot" % index)
    try:
        return parse_fields(raw)
    except InputError as problem:
        raise InputError("loan %s: %s" % (name, problem))


def parse_document(data: bytes) -> Document:
    try:
        raw = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise InputError("not valid UTF-8 JSON")
    top = only_keys(raw, ("index_table", "loans"), "the document")
    index = parse_index(need(top, "index_table"))
    rows = need(top, "loans")
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_LOANS:
        raise InputError("loans must hold 1 to %d loans" % MAX_LOANS)
    loans: List[Loan] = []
    for position, row in enumerate(rows):
        loan = parse_loan(row, position)
        if any(other.id == loan.id for other in loans):
            raise InputError("duplicate loan id %s" % loan.id)
        loans.append(loan)
    return Document(index, loans)
