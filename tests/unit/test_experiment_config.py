"""Experiment config: frozen, validated, and stably hashed."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pydantic
import pytest
from hypothesis import given
from hypothesis import strategies as st

from crucible.core.types import RealismLevel, RunMode
from crucible.experiments.config import (
    DataConfig,
    ExecutionConfig,
    ExperimentConfig,
    ExperimentHeader,
    NoSpreadConfig,
    StrategyConfig,
    config_hash,
    derive_config,
)


def _header(seed: int = 42, name: str = "momentum_daily") -> ExperimentHeader:
    return ExperimentHeader(
        name=name,
        family="momentum_daily_sweep",
        mode=RunMode.EVALUATION,
        seed=seed,
        realism_level=RealismLevel.BASIC_FRICTION,
    )


def test_header_is_frozen() -> None:
    header = _header()
    with pytest.raises(pydantic.ValidationError):
        header.seed = 1  # type: ignore[misc]  # the freeze under test


def test_unknown_fields_are_refused() -> None:
    with pytest.raises(pydantic.ValidationError):
        ExperimentHeader.model_validate(
            {
                "name": "x",
                "family": "y",
                "mode": "evaluation",
                "seed": 1,
                "realism_level": 1,
                "surprise": True,
            }
        )


def test_negative_seed_is_refused() -> None:
    with pytest.raises(pydantic.ValidationError):
        _header(seed=-1)


@given(seed=st.integers(min_value=0, max_value=2**31), name=st.text(min_size=1, max_size=30))
def test_hash_is_deterministic(seed: int, name: str) -> None:
    assert config_hash(_header(seed, name)) == config_hash(_header(seed, name))


def test_hash_changes_with_content() -> None:
    assert config_hash(_header(seed=1)) != config_hash(_header(seed=2))


def _config() -> ExperimentConfig:
    return ExperimentConfig(
        experiment=_header(),
        data=DataConfig(store=Path("data"), bars="bars", calendar="XNYS"),
        strategy=StrategyConfig(
            entrypoint="examples.trend_demo.strategy:TrendFollower", params={"lookback": 2}
        ),
        execution=ExecutionConfig(spread=NoSpreadConfig()),
        initial_cash=Decimal("100000"),
        start="2024-01-01",
        end="2024-01-02",
    )


def test_derive_config_keeps_unset_fields_unset_and_union_tags_valid() -> None:
    config = _config()
    assert "periods_per_year" not in config.model_fields_set
    assert config.execution.spread is not None
    assert "type" not in config.execution.spread.model_fields_set  # defaulted union tag
    derived = derive_config(config, lambda raw: None)
    assert "periods_per_year" not in derived.model_fields_set
    assert "stats_window" not in derived.execution.model_fields_set
    assert isinstance(derived.execution.spread, NoSpreadConfig)
    assert derived.execution.spread == config.execution.spread
    assert config_hash(derived) == config_hash(config)


def test_derive_config_validates_the_edit_after_pruning() -> None:
    config = _config()

    def edit(raw: dict[str, object]) -> None:
        raw["start"] = "2023-01-01"

    derived = derive_config(config, edit)
    assert derived.start == "2023-01-01"
    assert "periods_per_year" not in derived.model_fields_set
