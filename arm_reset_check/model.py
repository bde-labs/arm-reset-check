from datetime import date
from decimal import Decimal
from typing import Dict, List, NamedTuple, Optional, Tuple

MAX_FILE_BYTES = 200000
MAX_LOANS = 100
MAX_CHANGES = 60
MAX_INDEX_ROWS = 2000
PLANS = ("4926", "4927", "4928", "4929", "custom")
TIE_RULES = ("down", "up")
D = Decimal
ZERO = D(0)
EIGHTH = D(8)
CENT = D("0.01")
RATE_TOLERANCE = D("0.0001")
PAYMENT_TOLERANCE = D("0.01")
# plan: (first-change cap, periodic cap, lifetime cap) in percentage points
PLAN_CAPS: Dict[str, Tuple[Decimal, Decimal, Decimal]] = {
    "4926": (D(2), D(1), D(5)), "4927": (D(2), D(1), D(5)), "4928": (D(5), D(1), D(5)), "4929": (D(5), D(1), D(5)),
}
PRE_2015 = date(2015, 1, 10)


class InputError(Exception):
    pass


class Stated(NamedTuple):
    index_date: Optional[date]
    index: Optional[Decimal]
    rate: Optional[Decimal]
    payment: Optional[Decimal]


class Notices(NamedTuple):
    d_sent: Optional[date]
    c_sent: Optional[date]


class Change(NamedTuple):
    day: date
    due: date
    balance: Decimal
    months: int
    prior_rate: Decimal
    prior_payment: Decimal
    stated: Stated
    notices: Optional[Notices]


class Loan(NamedTuple):
    id: str
    consummation: date
    origination: date
    term: int
    plan: str
    initial: Decimal
    margin: Decimal
    lookback: int
    interval: int
    tie: str
    first_cap: Decimal
    periodic_cap: Decimal
    life_cap: Decimal
    bounds: Dict[str, Decimal]
    estimate: bool
    changes: List[Change]


class Document(NamedTuple):
    index: Dict[date, Decimal]
    loans: List[Loan]


class Finding(NamedTuple):
    file: str
    loan: str
    change: str
    check: str
    severity: str
    message: str


class ChangeResult(NamedTuple):
    findings: List[Finding]
    figures: List[Tuple[str, str]]
