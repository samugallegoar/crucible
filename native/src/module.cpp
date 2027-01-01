// Crucible native prop simulation skeleton (ADR-0122).
//
// Standard C++20 only. This milestone exposes the interface version, the capability declaration
// and a probe over the exact per-phase array layout the milestone-2 engine will consume. It does
// not simulate rules: the Python engine remains the reference and does all the work.
//
// Checksum contract: FNV-1a 64-bit (offset 14695981039346656037, prime 1099511628211), byte by
// byte over little-endian 8-byte signed integers for int64 fields and one byte (0/1) for booleans,
// in the exact order written in probe_phase() below. The checksum is a pure probe (wrapping uint64
// arithmetic is its definition); simulation money and tick arithmetic must refuse overflow.

#include <nanobind/nanobind.h>
#include <nanobind/ndarray.h>
#include <nanobind/stl/string.h>
#include <nanobind/stl/tuple.h>
#include <nanobind/stl/vector.h>

#include <cstdint>
#include <stdexcept>
#include <string>
#include <vector>

namespace nb = nanobind;

namespace {

constexpr std::uint64_t kFnvOffset = 14695981039346656037ULL;
constexpr std::uint64_t kFnvPrime = 1099511628211ULL;

void mix_byte(std::uint64_t& hash, std::uint8_t value) {
    hash ^= value;
    hash *= kFnvPrime;
}

void mix_i64(std::uint64_t& hash, std::int64_t value) {
    const auto bits = static_cast<std::uint64_t>(value);
    for (int shift = 0; shift < 64; shift += 8) {
        mix_byte(hash, static_cast<std::uint8_t>((bits >> shift) & 0xFFU));
    }
}

void mix_bool(std::uint64_t& hash, bool value) {
    mix_byte(hash, value ? 1U : 0U);
}

using Int64Array = nb::ndarray<const std::int64_t, nb::ndim<1>, nb::c_contig, nb::device::cpu>;
using BoolArray = nb::ndarray<const bool, nb::ndim<1>, nb::c_contig, nb::device::cpu>;

void require_len(const char* name, std::size_t actual, std::size_t expected) {
    if (actual != expected) {
        throw std::invalid_argument(
            std::string(name) + ": expected " + std::to_string(expected) + " elements, got " +
            std::to_string(actual));
    }
}

struct ProbeResult {
    std::int64_t n_bars = 0;
    std::int64_t tradable_bars = 0;
    std::int64_t roll_count = 0;
    std::int64_t first_time_ns = 0;
    std::int64_t last_time_ns = 0;
    std::uint64_t checksum = 0;
};

ProbeResult probe_phase(
    Int64Array times,
    Int64Array open_ticks,
    Int64Array high_ticks,
    Int64Array low_ticks,
    Int64Array close_ticks,
    BoolArray trades,
    Int64Array decided,
    Int64Array close_ns,
    BoolArray segment_boundary,
    Int64Array rule_days,
    Int64Array spread_open,
    Int64Array slip_open,
    Int64Array spread_close,
    Int64Array slip_close,
    Int64Array roll_index,
    Int64Array roll_old_ticks,
    Int64Array roll_new_ticks,
    Int64Array roll_reference_time,
    Int64Array roll_mode,
    std::int64_t fees_per_side,
    std::int64_t tick_micro,
    std::int64_t bar_ns,
    std::int64_t capital_micro,
    std::int64_t stop_ticks,
    std::int64_t target_ticks,
    std::int64_t target_fill_through_ticks,
    bool fill_at_close,
    bool require_signal_reset,
    std::int64_t liquidation_extra_slippage_ticks,
    std::int64_t extra_slippage_ticks,
    std::int64_t signal_delay_bars,
    bool has_initial_blocked_target,
    std::int64_t initial_blocked_target) {
    const std::size_t n = times.shape(0);
    if (n == 0) {
        throw std::invalid_argument("probe_phase: a phase has at least one bar");
    }
    require_len("open_ticks", open_ticks.shape(0), n);
    require_len("high_ticks", high_ticks.shape(0), n);
    require_len("low_ticks", low_ticks.shape(0), n);
    require_len("close_ticks", close_ticks.shape(0), n);
    require_len("trades", trades.shape(0), n);
    require_len("decided", decided.shape(0), n);
    require_len("close_ns", close_ns.shape(0), n);
    require_len("segment_boundary", segment_boundary.shape(0), n);
    require_len("rule_days", rule_days.shape(0), n);
    require_len("spread_open", spread_open.shape(0), n);
    require_len("slip_open", slip_open.shape(0), n);
    require_len("spread_close", spread_close.shape(0), n);
    require_len("slip_close", slip_close.shape(0), n);
    const std::size_t m = roll_index.shape(0);
    require_len("roll_old_ticks", roll_old_ticks.shape(0), m);
    require_len("roll_new_ticks", roll_new_ticks.shape(0), m);
    require_len("roll_reference_time", roll_reference_time.shape(0), m);
    require_len("roll_mode", roll_mode.shape(0), m);
    if (tick_micro <= 0) {
        throw std::invalid_argument("probe_phase: tick_micro must be positive");
    }
    if (bar_ns <= 0) {
        throw std::invalid_argument("probe_phase: bar_ns must be positive");
    }
    if (fees_per_side < 0) {
        throw std::invalid_argument("probe_phase: fees_per_side must be non-negative");
    }

    std::uint64_t hash = kFnvOffset;
    const auto mix_i64_array = [&hash](const Int64Array& values) {
        const std::size_t count = values.shape(0);
        const std::int64_t* data = values.data();
        for (std::size_t i = 0; i < count; ++i) {
            mix_i64(hash, data[i]);
        }
    };
    const auto mix_bool_array = [&hash](const BoolArray& values) {
        const std::size_t count = values.shape(0);
        const bool* data = values.data();
        for (std::size_t i = 0; i < count; ++i) {
            mix_bool(hash, data[i]);
        }
    };

    mix_i64_array(times);
    mix_i64_array(open_ticks);
    mix_i64_array(high_ticks);
    mix_i64_array(low_ticks);
    mix_i64_array(close_ticks);
    mix_bool_array(trades);
    mix_i64_array(decided);
    mix_i64_array(close_ns);
    mix_bool_array(segment_boundary);
    mix_i64_array(rule_days);
    mix_i64_array(spread_open);
    mix_i64_array(slip_open);
    mix_i64_array(spread_close);
    mix_i64_array(slip_close);
    mix_i64_array(roll_index);
    mix_i64_array(roll_old_ticks);
    mix_i64_array(roll_new_ticks);
    mix_i64_array(roll_reference_time);
    mix_i64_array(roll_mode);
    for (const std::int64_t scalar : {
             fees_per_side,
             tick_micro,
             bar_ns,
             capital_micro,
             stop_ticks,
             target_ticks,
             target_fill_through_ticks,
             liquidation_extra_slippage_ticks,
             extra_slippage_ticks,
             signal_delay_bars,
             initial_blocked_target,
         }) {
        mix_i64(hash, scalar);
    }
    mix_bool(hash, fill_at_close);
    mix_bool(hash, require_signal_reset);
    mix_bool(hash, has_initial_blocked_target);

    std::int64_t tradable = 0;
    const bool* trade_data = trades.data();
    for (std::size_t i = 0; i < n; ++i) {
        tradable += trade_data[i] ? 1 : 0;
    }
    const std::int64_t* time_data = times.data();
    return ProbeResult{
        static_cast<std::int64_t>(n),
        tradable,
        static_cast<std::int64_t>(m),
        time_data[0],
        time_data[n - 1],
        hash,
    };
}

}  // namespace

NB_MODULE(crucible_native, m) {
    m.doc() = "Optional native simulation engine for Crucible prop attempts (ADR-0122)";

    m.def("interface_version", []() { return 1; },
          "The native interface version this module implements.");
    m.def("simulation_ready", []() { return false; },
          "Whether the simulation loop is implemented in this native build.");
    m.def("supported_rule_variants", []() {
              return std::vector<std::tuple<std::string, std::string, std::string>>{};
          },
          "The explicit (kind, field, canonical value) whitelist the native engine implements "
          "(empty in the milestone-1 skeleton).");

    nb::class_<ProbeResult>(m, "ProbeResult")
        .def_ro("n_bars", &ProbeResult::n_bars)
        .def_ro("tradable_bars", &ProbeResult::tradable_bars)
        .def_ro("roll_count", &ProbeResult::roll_count)
        .def_ro("first_time_ns", &ProbeResult::first_time_ns)
        .def_ro("last_time_ns", &ProbeResult::last_time_ns)
        .def_ro("checksum", &ProbeResult::checksum);

    m.def("probe_phase", &probe_phase, nb::arg("times"), nb::arg("open_ticks"),
          nb::arg("high_ticks"), nb::arg("low_ticks"), nb::arg("close_ticks"),
          nb::arg("trades"), nb::arg("decided"), nb::arg("close_ns"),
          nb::arg("segment_boundary"), nb::arg("rule_days"), nb::arg("spread_open"),
          nb::arg("slip_open"), nb::arg("spread_close"), nb::arg("slip_close"),
          nb::arg("roll_index"), nb::arg("roll_old_ticks"), nb::arg("roll_new_ticks"),
          nb::arg("roll_reference_time"), nb::arg("roll_mode"), nb::arg("fees_per_side"),
          nb::arg("tick_micro"), nb::arg("bar_ns"), nb::arg("capital_micro"),
          nb::arg("stop_ticks"), nb::arg("target_ticks"),
          nb::arg("target_fill_through_ticks"), nb::arg("fill_at_close"),
          nb::arg("require_signal_reset"), nb::arg("liquidation_extra_slippage_ticks"),
          nb::arg("extra_slippage_ticks"), nb::arg("signal_delay_bars"),
          nb::arg("has_initial_blocked_target"), nb::arg("initial_blocked_target"),
          "Validate and checksum one phase's real integer array layout.");
}
