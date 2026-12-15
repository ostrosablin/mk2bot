from __future__ import annotations

from mk2ai import HeuristicController, RandomController, play_match


def test_heuristic_has_statistically_significant_fixed_seed_edge() -> None:
    wins = 0
    games = 16
    for seed in range(games):
        heuristic = HeuristicController()
        random = RandomController(seed=10_000 + seed)
        controllers = {-1: heuristic, -2: random}
        if seed % 2:
            controllers = {-2: random, -1: heuristic}
        result = play_match(controllers, seed=seed)
        wins += result.winner_id == -1
    assert wins >= 13
    probability = wins / games
    z = 1.96
    denominator = 1 + z * z / games
    centre = probability + z * z / (2 * games)
    margin = z * (
        probability * (1 - probability) / games + z * z / (4 * games * games)
    ) ** 0.5
    wilson_lower_bound = (centre - margin) / denominator
    assert wilson_lower_bound > 0.5


def test_matches_with_all_supported_player_counts_finish() -> None:
    for player_count in range(2, 6):
        controllers = {-1: HeuristicController()}
        controllers.update(
            {
                player_id: RandomController(seed=player_count * 100 - player_id)
                for player_id in range(-2, -player_count - 1, -1)
            }
        )
        result = play_match(controllers, seed=player_count)
        assert result.winner_id in controllers
        assert result.actions > 0
