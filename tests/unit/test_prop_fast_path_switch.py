"""The internal reference-path switch and engine choice reach every pool and shared path."""

from __future__ import annotations

import datetime as dt
import pickle
from typing import TYPE_CHECKING, Any, cast

from crucible.experiments import futures_prop
from crucible.prop import attempt as attempt_module
from crucible.prop import engine as engine_module
from crucible.prop.attempt import _fast_path_enabled, _reference_path, _set_fast_path
from crucible.prop.engine import (
    engine_announcements_enabled,
    engine_choice,
    engine_choice_context,
    set_engine_announcements_enabled,
    set_engine_choice,
)

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def _capturing_pool(captured: dict[str, object]) -> type[Any]:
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

        def shutdown(self, *, wait: bool = True, cancel_futures: bool = False) -> None:
            return None

    return FakePool


def test_reference_path_flag_and_engine_choice_reach_the_pool_initializer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    monkeypatch.setattr(futures_prop, "ProcessPoolExecutor", _capturing_pool(captured))
    try:
        with (
            _reference_path(),
            engine_choice_context("python"),
            futures_prop._open_attempt_pool("payload.pkl", 2),
        ):
            pass
        initargs = captured["initargs"]
        assert isinstance(initargs, tuple)
        assert captured["initializer"] is futures_prop._init_attempt_worker_from_file
        assert captured["max_workers"] == 2
        assert initargs[0] == "payload.pkl"
        assert initargs[1] is False
        assert initargs[2] == "python"
        assert _fast_path_enabled() is True  # the context restored the parent's flag
        with futures_prop._open_attempt_pool("payload.pkl", 2):
            pass
        initargs = captured["initargs"]
        assert isinstance(initargs, tuple)
        assert initargs[1] is True
        assert initargs[2] == "auto"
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
    previous_announcement = engine_announcements_enabled()
    previous_choice = engine_choice()
    try:
        _set_fast_path(True)
        futures_prop._init_attempt_worker_from_file(str(payload), fast_path=False)
        assert _fast_path_enabled() is False
        assert seen["inputs"] == {"marker": 1}
        assert attempt_module._FAST_PATH is False
        assert engine_choice() == "auto"
    finally:
        _set_fast_path(True)
        set_engine_choice(previous_choice)
        set_engine_announcements_enabled(previous_announcement)


def test_worker_initializer_applies_the_engine_choice_and_silences_stderr(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(futures_prop, "_init_attempt_worker", lambda inputs: None)
    payload = tmp_path / "inputs.pkl"
    with payload.open("wb") as handle:
        pickle.dump({"marker": 1}, handle)
    previous_announcement = engine_announcements_enabled()
    previous_choice = engine_choice()
    previous_line = engine_module._ANNOUNCED_LINE
    try:
        engine_module._ANNOUNCED_LINE = None
        set_engine_choice("auto")
        futures_prop._init_attempt_worker_from_file(str(payload), fast_path=True, choice="python")
        assert engine_choice() == "python"
        assert engine_announcements_enabled() is False
        resolution = engine_module.resolve_engine("python")
        engine_module.record_resolution(resolution)
        assert engine_module.last_resolution() == resolution
        assert "prop engine:" not in capfd.readouterr().err
    finally:
        _set_fast_path(True)
        set_engine_choice(previous_choice)
        set_engine_announcements_enabled(previous_announcement)
        engine_module._ANNOUNCED_LINE = previous_line


def test_shared_preparation_in_process_path_uses_the_captured_engine_choice() -> None:
    session = None
    with engine_choice_context("python"):
        session = futures_prop._AttemptPoolSession(cast(Any, {}), max_workers=1)
    assert engine_choice() == "auto"

    seen: list[str] = []

    class Runner:
        def attempt(self, start: dt.date, cell: object) -> object:
            seen.append(engine_choice())
            return ("result", start, cell)

    assert session is not None
    results = session.simulate(
        [Runner()],
        [(0, dt.date(2024, 6, 3), None)],
        cast(Any, {}),
    )
    assert seen == ["python"]
    assert results == [("result", dt.date(2024, 6, 3), None)]
    assert engine_choice() == "auto"


def test_shared_preparation_pool_path_passes_the_captured_engine_choice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    monkeypatch.setattr(futures_prop, "ProcessPoolExecutor", _capturing_pool(captured))
    with engine_choice_context("python"):
        session = futures_prop._AttemptPoolSession(cast(Any, {}), max_workers=2)
    assert engine_choice() == "auto"
    try:
        with session:
            assert (
                session.simulate(
                    lambda: (_ for _ in ()).throw(AssertionError("pool path must not build")),
                    [(0, dt.date(2024, 6, 3), None)],
                    cast(Any, {}),
                )
                == []
            )
        initargs = captured["initargs"]
        assert isinstance(initargs, tuple)
        assert initargs[1] is True
        assert initargs[2] == "python"
        assert engine_choice() == "auto"
    finally:
        session.close()
