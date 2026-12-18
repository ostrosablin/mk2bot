from __future__ import annotations

import argparse
import importlib
import json
import math
import multiprocessing
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, cast

from .controller import Controller, RandomController
from .evaluation import EvaluationWeights, PositionEvaluator
from .heuristic import HeuristicController
from .match import play_match

BASELINE_ARM = "baseline"
DEFAULT_FACTORY = "mk2ai.benchmark:heuristic_controller"


@dataclass(frozen=True, slots=True)
class ControllerSpec:
    name: str
    factory: str = DEFAULT_FACTORY
    kwargs: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class BenchmarkTask:
    arm: str
    player_count: int
    champion_seat: int
    use_promo: bool
    replicate: int
    seed: int
    challenger: ControllerSpec
    opponents: ControllerSpec


@dataclass(frozen=True, slots=True)
class MatchObservation:
    arm: str
    player_count: int
    champion_seat: int
    use_promo: bool
    replicate: int
    seed: int
    champion_won: bool
    winner_id: int | None
    actions: int
    turn: int
    final_round: int
    seconds: float

    @property
    def schedule(self) -> tuple[int, int, bool, int]:
        return (
            self.player_count,
            self.champion_seat,
            self.use_promo,
            self.replicate,
        )


@dataclass(frozen=True, slots=True)
class PlayerCountComparison:
    arm: str
    player_count: int
    paired_matches: int
    candidate_wins: int
    baseline_wins: int
    candidate_win_rate: float
    baseline_win_rate: float
    candidate_interval: tuple[float, float]
    baseline_interval: tuple[float, float]
    paired_delta: float
    paired_interval: tuple[float, float]
    non_inferiority_margin: float
    non_inferior: bool
    nonnegative_delta: bool
    average_candidate_actions: float
    average_baseline_actions: float
    average_candidate_seconds: float
    average_baseline_seconds: float


@dataclass(frozen=True, slots=True)
class BenchmarkReport:
    base_seed: int
    games_per_seat: int
    observations: tuple[MatchObservation, ...]
    comparisons: tuple[PlayerCountComparison, ...]

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def heuristic_controller(
    *,
    match_seed: int,
    noise: float = 0.0,
    seed: int | None = None,
    weights: Mapping[str, Any] | None = None,
) -> HeuristicController:
    evaluation_weights = EvaluationWeights(**dict(weights or {}))
    return HeuristicController(
        noise=noise,
        seed=match_seed if seed is None else seed,
        evaluator=PositionEvaluator(evaluation_weights),
    )


def random_controller(
    *,
    match_seed: int,
    seed: int | None = None,
) -> RandomController:
    return RandomController(seed=match_seed if seed is None else seed)


def make_controller(spec: ControllerSpec, match_seed: int) -> Controller:
    module_name, separator, attribute = spec.factory.rpartition(":")
    if not separator or not module_name or not attribute:
        raise ValueError(f"Controller factory must be module:attribute: {spec.factory}")
    module = importlib.import_module(module_name)
    factory = cast(Callable[..., Controller], getattr(module, attribute))
    return factory(match_seed=match_seed, **spec.kwargs)


def _play_task(task: BenchmarkTask) -> MatchObservation:
    champion_id = -(task.champion_seat + 1)
    controllers = {
        -(seat + 1): make_controller(
            task.challenger if seat == task.champion_seat else task.opponents,
            task.seed + seat,
        )
        for seat in range(task.player_count)
    }
    started = time.perf_counter()
    result = play_match(
        controllers,
        seed=task.seed,
        use_promo=task.use_promo,
        randomize_players=False,
    )
    seconds = time.perf_counter() - started
    return MatchObservation(
        task.arm,
        task.player_count,
        task.champion_seat,
        task.use_promo,
        task.replicate,
        task.seed,
        result.winner_id == champion_id,
        result.winner_id,
        result.actions,
        result.turn,
        result.final_round,
        seconds,
    )


def run_benchmark(
    candidates: Sequence[ControllerSpec],
    *,
    baseline: ControllerSpec | None = None,
    opponents: ControllerSpec | None = None,
    player_counts: Sequence[int] = (2, 3, 4, 5),
    games_per_seat: int = 1,
    base_seed: int = 20_000,
    workers: int = 1,
    non_inferiority_margin: float = 0.025,
    progress: Callable[[int, int], None] | None = None,
) -> BenchmarkReport:
    baseline = baseline or ControllerSpec(BASELINE_ARM)
    opponents = opponents or baseline
    if not candidates:
        raise ValueError("At least one candidate is required")
    if games_per_seat < 1:
        raise ValueError("games_per_seat must be positive")
    if workers < 1:
        raise ValueError("workers must be positive")
    if non_inferiority_margin < 0:
        raise ValueError("non_inferiority_margin must be non-negative")
    if not player_counts or any(count not in range(2, 6) for count in player_counts):
        raise ValueError("player_counts must contain values from 2 to 5")
    if len(set(player_counts)) != len(player_counts):
        raise ValueError("player_counts must not contain duplicates")
    arm_names = [candidate.name for candidate in candidates]
    if BASELINE_ARM in arm_names or len(set(arm_names)) != len(arm_names):
        raise ValueError("Candidate names must be unique and different from baseline")

    tasks: list[BenchmarkTask] = []
    for player_count in player_counts:
        for champion_seat in range(player_count):
            for use_promo in (False, True):
                for replicate in range(games_per_seat):
                    seed = (
                        base_seed
                        + player_count * 10_000_019
                        + champion_seat * 1_000_033
                        + int(use_promo) * 100_003
                        + replicate * 97
                    )
                    control = BenchmarkTask(
                        BASELINE_ARM,
                        player_count,
                        champion_seat,
                        use_promo,
                        replicate,
                        seed,
                        baseline,
                        opponents,
                    )
                    tasks.append(control)
                    tasks.extend(
                        BenchmarkTask(
                            candidate.name,
                            player_count,
                            champion_seat,
                            use_promo,
                            replicate,
                            seed,
                            candidate,
                            opponents,
                        )
                        for candidate in candidates
                    )

    observations: list[MatchObservation] = []
    if workers == 1:
        for task in tasks:
            observations.append(_play_task(task))
            if progress is not None:
                progress(len(observations), len(tasks))
    else:
        context = multiprocessing.get_context("spawn")
        with ProcessPoolExecutor(max_workers=workers, mp_context=context) as executor:
            futures = [executor.submit(_play_task, task) for task in tasks]
            for future in as_completed(futures):
                observations.append(future.result())
                if progress is not None:
                    progress(len(observations), len(tasks))
        observations.sort(
            key=lambda item: (
                item.player_count,
                item.champion_seat,
                item.use_promo,
                item.replicate,
                item.arm,
            )
        )
    comparisons = compare_observations(
        observations,
        arm_names,
        player_counts,
        non_inferiority_margin,
    )
    return BenchmarkReport(
        base_seed,
        games_per_seat,
        tuple(observations),
        comparisons,
    )


def compare_observations(
    observations: Sequence[MatchObservation],
    arms: Sequence[str],
    player_counts: Sequence[int],
    non_inferiority_margin: float = 0.025,
) -> tuple[PlayerCountComparison, ...]:
    controls = {
        observation.schedule: observation
        for observation in observations
        if observation.arm == BASELINE_ARM
    }
    comparisons = []
    for arm in arms:
        for player_count in player_counts:
            candidates = [
                observation
                for observation in observations
                if observation.arm == arm
                and observation.player_count == player_count
            ]
            paired = [
                (candidate, controls[candidate.schedule]) for candidate in candidates
            ]
            if not paired:
                raise ValueError(
                    f"No observations for {arm} with {player_count} players"
                )
            differences = [
                int(candidate.champion_won) - int(control.champion_won)
                for candidate, control in paired
            ]
            candidate_wins = sum(candidate.champion_won for candidate, _ in paired)
            baseline_wins = sum(control.champion_won for _, control in paired)
            paired_delta = sum(differences) / len(differences)
            standard_error = _sample_standard_error(differences)
            margin = 1.96 * standard_error
            comparisons.append(
                PlayerCountComparison(
                    arm,
                    player_count,
                    len(paired),
                    candidate_wins,
                    baseline_wins,
                    candidate_wins / len(paired),
                    baseline_wins / len(paired),
                    wilson_interval(candidate_wins, len(paired)),
                    wilson_interval(baseline_wins, len(paired)),
                    paired_delta,
                    (
                        max(-1.0, paired_delta - margin),
                        min(1.0, paired_delta + margin),
                    ),
                    non_inferiority_margin,
                    paired_delta - margin >= -non_inferiority_margin,
                    paired_delta >= 0,
                    sum(candidate.actions for candidate, _ in paired) / len(paired),
                    sum(control.actions for _, control in paired) / len(paired),
                    sum(candidate.seconds for candidate, _ in paired) / len(paired),
                    sum(control.seconds for _, control in paired) / len(paired),
                )
            )
    return tuple(comparisons)


def wilson_interval(wins: int, total: int) -> tuple[float, float]:
    if not 0 <= wins <= total or total < 1:
        raise ValueError("Wilson interval requires 0 <= wins <= total and total > 0")
    z = 1.96
    probability = wins / total
    denominator = 1 + z * z / total
    centre = probability + z * z / (2 * total)
    margin = z * math.sqrt(
        probability * (1 - probability) / total + z * z / (4 * total * total)
    )
    return (centre - margin) / denominator, (centre + margin) / denominator


def _sample_standard_error(values: Sequence[int]) -> float:
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
    return math.sqrt(variance / len(values))


def parse_controller_spec(name: str, payload: str) -> ControllerSpec:
    data = json.loads(payload)
    if not isinstance(data, dict):
        raise ValueError("Controller specification must be a JSON object")
    factory = data.pop("factory", DEFAULT_FACTORY)
    kwargs = data.pop("kwargs", data)
    if not isinstance(factory, str) or not isinstance(kwargs, dict):
        raise ValueError("Controller factory and kwargs have invalid types")
    return ControllerSpec(name, factory, kwargs)


def _candidate_argument(value: str) -> ControllerSpec:
    name, separator, payload = value.partition("=")
    if not separator or not name:
        raise argparse.ArgumentTypeError("Candidate must have the form NAME=JSON")
    try:
        return parse_controller_spec(name, payload)
    except (json.JSONDecodeError, ValueError) as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def _baseline_argument(value: str) -> ControllerSpec:
    try:
        return parse_controller_spec(BASELINE_ARM, value)
    except (json.JSONDecodeError, ValueError) as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def _opponents_argument(value: str) -> ControllerSpec:
    try:
        return parse_controller_spec("opponents", value)
    except (json.JSONDecodeError, ValueError) as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def _player_counts(value: str) -> tuple[int, ...]:
    try:
        counts = tuple(int(item) for item in value.split(","))
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            "Player counts must be comma-separated integers"
        ) from error
    if not counts or any(count not in range(2, 6) for count in counts):
        raise argparse.ArgumentTypeError("Player counts must be between 2 and 5")
    return counts


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Paired, seat-balanced controller benchmarks"
    )
    parser.add_argument(
        "--candidate",
        action="append",
        type=_candidate_argument,
        default=[],
        help="NAME=JSON; JSON keys are heuristic options or factory/kwargs",
    )
    parser.add_argument("--baseline", type=_baseline_argument)
    parser.add_argument("--opponents", type=_opponents_argument)
    parser.add_argument("--players", type=_player_counts, default=(2, 3, 4, 5))
    parser.add_argument(
        "--games",
        type=int,
        default=1,
        help="Replicates per seat and promo mode",
    )
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--seed", type=int, default=20_000)
    parser.add_argument("--margin", type=float, default=0.025)
    parser.add_argument("--output", type=Path)
    arguments = parser.parse_args(argv)
    candidates = arguments.candidate or [ControllerSpec("challenger")]

    def report_progress(completed: int, total: int) -> None:
        interval = max(1, total // 20)
        if completed == total or completed % interval == 0:
            print(f"completed {completed}/{total}", file=sys.stderr, flush=True)

    report = run_benchmark(
        candidates,
        baseline=arguments.baseline,
        opponents=arguments.opponents,
        player_counts=arguments.players,
        games_per_seat=arguments.games,
        base_seed=arguments.seed,
        workers=arguments.jobs,
        non_inferiority_margin=arguments.margin,
        progress=report_progress,
    )
    for item in report.comparisons:
        candidate_low, candidate_high = item.candidate_interval
        delta_low, delta_high = item.paired_interval
        print(
            f"{item.arm} n={item.player_count} "
            f"wins={item.candidate_wins}/{item.paired_matches} "
            f"baseline={item.baseline_wins}/{item.paired_matches} "
            f"rate={item.candidate_win_rate:.3f} "
            f"CI95=[{candidate_low:.3f},{candidate_high:.3f}] "
            f"delta={item.paired_delta:+.3f} "
            f"paired_CI95=[{delta_low:+.3f},{delta_high:+.3f}] "
            f"nonnegative={item.nonnegative_delta} "
            f"non_inferior={item.non_inferior} "
            f"seconds={item.average_candidate_seconds:.2f}"
        )
    if arguments.output is not None:
        arguments.output.write_text(
            json.dumps(report.as_dict(), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
