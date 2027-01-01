"""The private reference-path switch must reach spawn pool workers (ADR-0116)."""

from __future__ import annotations

import datetime as dt
import pickle
from typing import TYPE_CHECKING

from crucible.experiments import futures_prop
from crucible.prop import attempt as attempt_module
from crucible.prop.attempt import _fast_path_enabled, _reference_path, _set_fast_path
from crucible.prop.engine import engine_choice, engine_choice_context, set_engine_choice

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_reference_path_flag_is_passed_to_the_pool_initializer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    class FakePool:
        def __init__(
            self,
            *,
            max_workers: int | None = None,
            initializer: object = None,
            initargs: tuple[object, ...] = (),
            mp_context: object = None,
        ) -> None:
            captured["max_workers"] = max_workers
            captured["initializer"] = initializer
            captured["initargs"] = initargs
            captured["mp_context"] = mp_context

        def __enter__(self) -> FakePool:
            return self

        def __exit__(self, *exc: object) -> None:
            return None

        def map(self, fn: object, tasks: object) -> list[object]:
            return []

    monkeypatch.setattr(futures_prop, "ProcessPoolExecutor", FakePool)
    tasks = [(0, dt.date(2024, 6, 3), None)]
    payload = object()
    try:
        with _reference_path():
            result = futures_prop._simulate_attempts([], tasks, payload, 2)  # type: ignore[arg-type]
        assert result == []
        initargs = captured["initargs"]
        assert isinstance(initargs, tuple)
        assert captured["initializer"] is futures_prop._init_attempt_worker_from_file
        assert initargs[1] is False
        assert initargs[2] == "auto"
        assert _fast_path_enabled() is True  # the context restored the parent's flag
        with engine_choice_context("python"):
            futures_prop._simulate_attempts([], tasks, payload, 2)  # type: ignore[arg-type]
        initargs = captured["initargs"]
        assert isinstance(initargs, tuple)
        assert initargs[1] is True
        assert initargs[2] == "python"
        assert engine_choice() == "auto"
    finally:
        _set_fast_path(True)


def test_worker_initializer_applies_the_reference_flag(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: dict[str, object] = {}

    def fake_init(inputs: object) -> None:
        seen["inputs"] = inputs

    monkeypatch.setattr(futures_prop, "_init_attempt_worker", fake_init)
    payload = tmp_path / "inputs.pkl"
    with payload.open("wb") as handle:
        pickle.dump({"marker": 1}, handle)
    try:
        _set_fast_path(True)
        futures_prop._init_attempt_worker_from_file(str(payload), fast_path=False)
        assert _fast_path_enabled() is False
        assert seen["inputs"] == {"marker": 1}
        assert attempt_module._FAST_PATH is False
    finally:
        _set_fast_path(True)


def test_worker_initializer_applies_the_engine_choice(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(futures_prop, "_init_attempt_worker", lambda inputs: None)
    payload = tmp_path / "inputs.pkl"
    with payload.open("wb") as handle:
        pickle.dump({"marker": 1}, handle)
    try:
        set_engine_choice("auto")
        futures_prop._init_attempt_worker_from_file(str(payload), fast_path=True, choice="python")
        assert engine_choice() == "python"
    finally:
        set_engine_choice("auto")
