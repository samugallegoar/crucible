"""Core value types: timestamps, identifiers, currency, enums.

Units and timing semantics
--------------------------
- All internal timestamps are UTC epoch nanoseconds as ``int64`` (``TimestampNs``).
  Timezones exist only at I/O boundaries and inside calendars (ADR-0004).
- Money amounts on the ledger are ``decimal.Decimal``; prices/returns/analytics
  are floats. The boundary is documented in ``crucible/accounting``.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from datetime import datetime
from typing import Final, NewType

# --------------------------------------------------------------------------- time

TimestampNs = NewType("TimestampNs", int)
"""UTC epoch nanoseconds. The only internal representation of time."""

NS_PER_US: Final[int] = 1_000
NS_PER_MS: Final[int] = 1_000_000
NS_PER_S: Final[int] = 1_000_000_000


def to_timestamp_ns(dt: datetime) -> TimestampNs:
    """Convert a timezone-aware datetime to internal UTC nanoseconds.

    Raises ``ValueError`` on naive datetimes: naive wall-clock time is exactly
    the ambiguity this codebase refuses to tolerate. Use only at I/O boundaries.
    """
    if dt.tzinfo is None:
        msg = f"naive datetime {dt!r}: internal time is UTC ns; attach a timezone at the boundary"
        raise ValueError(msg)
    return TimestampNs(int(dt.timestamp() * NS_PER_S))


# --------------------------------------------------------------------- identifiers

Symbol = NewType("Symbol", str)
Currency = NewType("Currency", str)
OrderId = NewType("OrderId", str)
TradeId = NewType("TradeId", str)
FillId = NewType("FillId", str)
EventId = NewType("EventId", str)
ExperimentId = NewType("ExperimentId", str)
DatasetId = NewType("DatasetId", str)
StrategyId = NewType("StrategyId", str)

# --------------------------------------------------------------------------- enums


class OrderSide(enum.Enum):
    BUY = "buy"
    SELL = "sell"


class OrderType(enum.Enum):
    """Order types."""

    MARKET = "market"
    LIMIT = "limit"
    STOP = "stop"
    STOP_LIMIT = "stop_limit"
    TRAILING_STOP = "trailing_stop"
    BRACKET = "bracket"
    OCO = "oco"
    OTO = "oto"
    TWAP = "twap"
    VWAP = "vwap"
    PARTICIPATION = "participation"
    MARKET_ON_CLOSE = "market_on_close"
    """Fills at the close of the bar that ends at ``close_at`` (a session close), if it arrived
    before that bar opened; otherwise rejected (ADR-0074)."""


class TimeInForce(enum.Enum):
    DAY = "day"
    GTC = "gtc"
    IOC = "ioc"
    FOK = "fok"
    GTD = "gtd"


class OrderState(enum.Enum):
    """Order lifecycle; legal transitions live in ``crucible.orders``."""

    CREATED = "created"
    SUBMITTED = "submitted"
    ACCEPTED = "accepted"
    PARTIALLY_FILLED = "partially_filled"
    FILLED = "filled"
    CANCELLED = "cancelled"
    REJECTED = "rejected"
    EXPIRED = "expired"


class RealismLevel(enum.IntEnum):
    """The realism ladder. Results carry their level as metadata."""

    FRICTIONLESS = 0
    BASIC_FRICTION = 1
    SPREAD_LATENCY = 2
    LIQUIDITY = 3
    IMPACT = 4
    MICROSTRUCTURE = 5


class RunMode(enum.Enum):
    """Optimization/evaluation separation."""

    OPTIMIZATION = "optimization"
    EVALUATION = "evaluation"


class MissingReason(enum.Enum):
    """Typed missingness. Scheme decided in ADR-0005."""

    MEASURED_EMPTY = "measured_empty"  # NaN: measured but empty
    UNAVAILABLE = "unavailable"  # not yet published as of `as_of`
    DELISTED = "delisted"
    MARKET_CLOSED = "market_closed"
    NO_LIQUIDITY = "no_liquidity"


class TransactionType(enum.Enum):
    """Ledger transaction types."""

    FILL = "fill"
    FEE = "fee"
    DIVIDEND = "dividend"
    BORROW = "borrow"
    FINANCING = "financing"
    FX = "fx"
    FUNDING = "funding"
    MARGIN_CALL = "margin_call"
    SETTLEMENT = "settlement"
    CORPORATE_ACTION = "corporate_action"


class CorporateActionType(enum.Enum):
    """Corporate actions the engine applies at ``effective_at``."""

    SPLIT = "split"
    REVERSE_SPLIT = "reverse_split"
    CASH_DIVIDEND = "cash_dividend"
    STOCK_DIVIDEND = "stock_dividend"
    SPINOFF = "spinoff"
    MERGER = "merger"
    SYMBOL_CHANGE = "symbol_change"
    DELISTING = "delisting"


# ------------------------------------------------------------------ the verdict vocabulary

MIN_TRADES: Final = 100
"""Fewer completed trades or round trips than this is "few": too few decisions to separate skill
from luck (ADR-0068, ADR-0124)."""

VERY_FEW_TRADES: Final = 30
"""Fewer completed trades or round trips than this is "very few" (ADR-0068, ADR-0124)."""

MIN_YEARS: Final = 5.0
"""A sample shorter than this is "short": it can sit entirely inside one market regime (ADR-0068,
ADR-0124)."""

VERY_SHORT_YEARS: Final = 2.0
"""A sample shorter than this is "very short" (ADR-0068, ADR-0124)."""

WIDE_SHARPE_INTERVAL: Final = 1.0
"""A 95 % Sharpe interval wider than this says the data cannot pin the ratio down (ADR-0068)."""

DSR_CONFIDENT: Final = 0.95
"""A deflated Sharpe ratio at or above this is confident enough for a positive reading (ADR-0068,
ADR-0114, ADR-0124)."""

VERDICT_LEVELS: Final = ("some_evidence", "not_conclusive", "no_edge_detected")
"""The one verdict vocabulary, strongest first (ADR-0068, ADR-0114).

It lives in the kernel because both the product reading (``crucible/product/summary.py``) and the
prop verdict (``crucible/prop/verdict.py``) speak it, and neither layer may import the other. A
second list of levels anywhere is a bug: the futures document, the product summary and the prop
verdict all read this tuple.
"""

_VERDICT_RANK: Final[dict[str, int]] = {
    "no_edge_detected": 0,
    "not_conclusive": 1,
    "some_evidence": 2,
}
"""How strong each level is. Adding evidence raises the rank; a blocker can only lower it."""


def verdict_rank(level: str) -> int:
    """The strength of a level (``no_edge_detected`` 0 ... ``some_evidence`` 2).

    Raises ``KeyError`` for a level outside :data:`VERDICT_LEVELS`; the callers that accept an
    arbitrary string validate it against the tuple first.
    """
    return _VERDICT_RANK[level]


@dataclass(frozen=True, slots=True)
class Flag:
    """One named caveat of a reading: a stable code and the sentence a person reads.

    Shared by the product summary (ADR-0068) and the prop verdict (ADR-0114). A flag is reported,
    never a blocker; the blockers are their own sorted list of codes.
    """

    code: str
    text: str
