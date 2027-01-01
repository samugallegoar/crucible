"""Core type semantics: time discipline and enum completeness."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from crucible.core.types import (
    DSR_CONFIDENT,
    MIN_TRADES,
    MIN_YEARS,
    NS_PER_S,
    VERY_FEW_TRADES,
    VERY_SHORT_YEARS,
    WIDE_SHARPE_INTERVAL,
    OrderState,
    RealismLevel,
    to_timestamp_ns,
)


def test_naive_datetime_is_refused() -> None:
    naive = datetime(2020, 1, 2, 15, 30)  # noqa: DTZ001 - the refusal under test
    with pytest.raises(ValueError, match="naive datetime"):
        to_timestamp_ns(naive)


def test_aware_datetime_converts_to_utc_ns() -> None:
    dt = datetime(2020, 1, 2, 0, 0, tzinfo=UTC)
    assert to_timestamp_ns(dt) == int(dt.timestamp()) * NS_PER_S


def test_realism_ladder_has_six_levels() -> None:
    assert [level.value for level in RealismLevel] == [0, 1, 2, 3, 4, 5]


def test_shared_verdict_thresholds_live_in_the_kernel_and_product_reexports_them() -> None:
    from crucible.product import summary

    assert summary.MIN_TRADES is MIN_TRADES
    assert summary.VERY_FEW_TRADES is VERY_FEW_TRADES
    assert summary.MIN_YEARS is MIN_YEARS
    assert summary.VERY_SHORT_YEARS is VERY_SHORT_YEARS
    assert summary.WIDE_SHARPE_INTERVAL is WIDE_SHARPE_INTERVAL
    assert summary.DSR_CONFIDENT is DSR_CONFIDENT


def test_order_lifecycle_states_match_prd() -> None:
    expected = {
        "CREATED",
        "SUBMITTED",
        "ACCEPTED",
        "PARTIALLY_FILLED",
        "FILLED",
        "CANCELLED",
        "REJECTED",
        "EXPIRED",
    }
    assert {state.name for state in OrderState} == expected
