# `crucible-native` — optional native prop simulation engine (ADR-0122)

A separate, optional C++20 distribution for the Crucible prop evaluation engine. Python remains
the reference engine and the core install never requires this package or a compiler.

Milestone 1 is a buildable skeleton: it exposes the interface version and capabilities and a
`probe_phase` function that takes the real per-phase integer array layout and returns a
trivially checkable `ProbeResult` (counts, first/last timestamp and an FNV-1a 64-bit checksum). It
does **not** simulate rules yet; `simulation_ready()` is `False` and
`supported_rule_variants()` is empty, so the Python selection seam (`crucible.prop.engine`)
always chooses Python under `auto` and refuses `native`.

## Build and install

Requires Python >= 3.12 and a C++20 compiler (MSVC 2022 Build Tools on Windows, GCC on Linux,
Clang on macOS). CMake and Ninja are injected into the isolated build environment by
`scikit-build-core`; only `uv` is used for Python packages.

```sh
uv build --wheel native
uv pip install --python .venv/Scripts/python.exe native/dist/crucible_native-*.whl
```

On POSIX use the venv's `bin/python`. The extension module imports as `crucible_native`.

## Interface (version 1)

- `interface_version() -> int`: `1`, matching `crucible.prop.engine.NATIVE_INTERFACE_VERSION`.
- `simulation_ready() -> bool`: `False` in milestone 1.
- `supported_rule_variants() -> list[tuple[str, str, str]]`: `[]` in milestone 1; milestone 2
  lists the explicit `(kind, field, canonical value)` whitelist it implements. The Python seam
  compares every behavioral field value of the ruleset against it before simulating; a missing
  triple is refused under `native` and falls back to Python under `auto`. A free numeric/Decimal
  field may be declared as `(kind, field, "*")`; `"*"` is refused for enum/Literal, string,
  boolean, mixed union and structured fields. The seam caches the ruleset's variant set per
  ruleset object so the check is not rebuilt per attempt.
- `probe_phase(...) -> ProbeResult`: validates the real per-phase arrays (`times`, tick OHLC,
  `trades`, `decided`, `close_ns`, `segment_boundary`, `rule_days`, spread/slippage tables, roll
  arrays, policy/cost scalars) and checksums them. The checksum is FNV-1a 64-bit over little-endian
  8-byte signed integers and one-byte booleans in the parameter order documented in
  `src/module.cpp`; `tests/unit/test_native_probe.py` computes the same value in Python.

## Rules of the port (ADR-0122)

- Python is the reference; any field difference is a native bug, compared through
  `crucible/prop/equivalence.py`.
- Standard C++20 only: no SIMD intrinsics, no compiler extensions, no fast-math (`/fp:strict`,
  `-fno-fast-math -ffp-contract=off`), no CPU extension assumption.
- Money and ticks are 64-bit integers with checked overflow (refused, never wrapped). Floating
  point is not used in the simulation loop.
- Time zones, session calendars and news windows are resolved in Python; native code receives
  integer arrays and day ordinals only.
- Threads (milestone 3) follow the existing `max_workers` (default CPU count, `1` works), share
  one read-only copy of the prepared arrays and merge results in start order.
- The module is optional and is not listed in the root `[project].dependencies`.
- The one-line stderr engine notice prints only when the native module is installed or the choice
  is not `auto`, never in a spawn pool worker (the parent prints once); `last_resolution()` is
  still recorded in every process.
- Milestone 2 implements the variants that shipped rulesets use and refuses every other field
  value; the whitelist is on kind, field and value, not kind alone. Nine mffu-studio rulesets trade
  only micro roots and cannot be evaluated on their own contract specs until micro specs exist
  (separate matter); the proof harness uses a synthetic ES-derived micro spec for them.
