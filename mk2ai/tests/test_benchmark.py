from __future__ import annotations

from mk2ai.benchmark import (
    ControllerSpec,
    parse_controller_spec,
    run_benchmark,
    wilson_interval,
)


def test_identical_controllers_have_zero_paired_delta_in_parallel() -> None:
    progress: list[tuple[int, int]] = []
    report = run_benchmark(
        [ControllerSpec("same")],
        player_counts=(2,),
        games_per_seat=1,
        base_seed=31_000,
        workers=2,
        progress=lambda completed, total: progress.append((completed, total)),
    )
    comparison = report.comparisons[0]
    assert comparison.paired_matches == 4
    assert comparison.candidate_wins == comparison.baseline_wins
    assert comparison.paired_delta == 0
    assert comparison.nonnegative_delta
    assert comparison.non_inferior
    assert progress[-1] == (8, 8)


def test_controller_spec_supports_evaluation_weight_overrides() -> None:
    spec = parse_controller_spec("long_horizon", '{"weights":{"horizon":7.5}}')
    assert spec.name == "long_horizon"
    assert spec.kwargs == {"weights": {"horizon": 7.5}}
    random = parse_controller_spec(
        "random", '{"factory":"mk2ai.benchmark:random_controller"}'
    )
    assert random.kwargs == {}


def test_wilson_interval_contains_observed_rate() -> None:
    low, high = wilson_interval(7, 10)
    assert 0 < low < 0.7 < high < 1
