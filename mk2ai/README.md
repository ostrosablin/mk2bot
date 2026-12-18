# mk2ai

Player controllers for Machi Koro 2. The package depends only on the public `mk2lib>=1.1.3,<2` API and contains no Telegram bot code. It has its own `pyproject.toml` and tests, so it can be moved to a separate repository without changing the Python code.

## Quick start

```python
from mk2ai import HeuristicController, apply_action
from mk2lib import MachiKoroGame

game = MachiKoroGame(-1)
game.join(-2)
game.start(-1, randomize_players=False)

controller = HeuristicController()
while not game.state.is_game_ended:
    action = controller.choose_action(game)
    assert apply_action(game, action)
    while not game.events.empty():
        game.events.get_nowait()
```

`HeuristicController(noise=0)` is fully determined by the current game state. It retains no history, selected strategy, or in-game messages between calls. The state can be restored with `MachiKoroGame.deserialize()` before any call.

To inspect a decision, use action ranking:

```python
for item in controller.rank_actions(game):
    print(item.action, item.score)
```

Player IDs are arbitrary. In particular, the caller may use negative IDs; player registration in `mk2bot` is outside this package's scope.

## Architecture

- `mk2ai/actions.py` — immutable `RollAction`, `BuildAction`, `ExchangeAction`, and `GiveAction` commands; legal-action generation and execution through `mk2lib`.
- `mk2ai/controller.py` — the common `Controller` protocol and `RandomController`.
- `mk2ai/heuristic.py` — action ranking, exact simulation on clones, and selection with configurable noise.
- `mk2ai/evaluation.py` — stateless position evaluation and expected net income per round.
- `mk2ai/strategy.py` — public strategic features: economic/combo engine, food attack, and landmark/launch-pad rush.
- `mk2ai/state.py` — a snapshot of the visible market.
- `mk2ai/dice.py` — exact outcomes and probabilities for one and two dice.
- `mk2ai/match.py` — a reproducible self-play runner for experiments and tests.
- `mk2ai/benchmark.py` — paired multiprocess benchmarking with seat rotation and a separate comparison for every player count.

The command layer is separate from the evaluator. A new controller—MCTS, rollout-based, or a learned model—can therefore reuse `legal_actions()` and `apply_action()` without changing the game engine.

## Decision algorithm

### Building, exchanging, and giving cards

For every legal action, the controller:

1. Clones the game using `serialize()`/`deserialize()`.
2. Applies the action through the actual `mk2lib` methods.
3. Obtains the real consequences: payments, landmark effects, extra turns, turn advancement, or victory.
4. Evaluates the resulting position from the original player's perspective.

This avoids duplicating rules in tactical calculations. For example, the engine itself executes launch-pad pricing, Airport's skip-build effect, Radio Tower, Park, and Shopping District.

### Choosing the number of dice

The controller enumerates six one-die outcomes and 15 distinguishable two-dice outcome classes. A two-dice class is identified by its total and whether it is a double; its probability is the sum of the probabilities of its ordered rolls. Together, the classes represent all 36 equally likely ordered outcomes.

Each outcome is executed on a clone with an explicitly constructed `Dice`. The calculation therefore sees:

- Red-card payment order and balance exhaustion.
- The active player's and opponents' blue, green, and purple cards.
- Doubles, no-income compensation, and other landmark effects.
- Mandatory exchanges and card gifts before evaluation.

The final roll value is the expected value of the outcome evaluations. This is not a rollout: unknown future dice are not sampled randomly.

### Hidden-information protection

`mk2lib` serialization includes deck order. The controller captures `PublicMarket` before simulation and passes only that snapshot to the consequence evaluator. After a purchase, an exhausted known card is removed from the snapshot, while newly revealed cards do not participate in the action evaluation. Reordering `est_low`, `est_high`, or `landmarks` without changing the public position does not change the ranking.

## Position evaluation

The internal utility is measured in nominal monetary units. It is a heuristic analogue of equity, not a calibrated probability of winning.

```text
U(player) = V(player) - 0.65 * max(V(opponents)) - 0.35 * mean(V(opponents))

V = coins
  + value of built landmarks
  + 6 * expected net income per round
  + readiness to finish the game
  + discounts and tempo
  - coin-hoarding risk
```

Immediate victory receives `+1_000_000`, and an opponent's victory receives `-1_000_000`, so no long-term evaluation can outweigh winning the game.

Expected income accounts for:

- Separate one- and two-dice distributions.
- The activation numbers of every card copy.
- Card color and whose turn it is.
- Reverse-order red payments and the coins actually available.
- Combo income from the current number of cards in the required category.
- Global `+1` modifiers from `shopping_mall`, `forge`, `farmers_market`, and `soda_bottling_plant`.
- `city_hall` and `charterhouse` compensation selected by the number of dice rather than by doubles; zero-income effects do not count as earnings and do not suppress compensation.
- Major establishments, `temple`, `tech_startup`, and `renovation_company`.
- An estimate of `business_center` exchange value.

For a hypothetical future turn, each player is modeled as choosing the number of dice that maximizes their own expected income. This provides a simple opponent model without hidden state. The controller separately checks its actual dice choice by exact enumeration on clones. For each actor and dice mode, the balance-delta vector for every player is computed once and reused when calculating expected income per round.

## Synergies and counterstrategies

### Card engines

- `flower_shop`: earns `3 × flower_garden`; without Flower Gardens it earns no coins. A Flower Garden itself earns on 4 while strengthening every Flower Shop.
- `food_warehouse`: counts all owned `food` cards, including the red `sushi_bar`, `cafe`, `family_restaurant`, and `hamburger_stand`. Red cards earn during opponents' turns while also strengthening the warehouse on 10–11.
- `furniture_factory`: scales with `forest` and `mine`; `forge` additionally increases the base income of `gear` cards.
- `winery`: scales with `vineyard` and `apple_orchard`.
- `shopping_mall`: strengthens every `bakery` and `convenience_store`; `farmers_market` strengthens Wheat and Corn Fields.
- `business_center`: changes the value of the whole combination rather than only card prices. The controller can give away an unsupported combo card and take a key card from an opponent's engine. It can also exchange the Business Center itself.
- `moving_company`: on a double, evaluation includes both the owner's loss and the previous player's gain. Giving away a useless card can be better when the alternative would destroy the owner's income.

Buying a strengthening landmark helps every player. The evaluator recalculates both sides' income, so strengthening an opponent is included in the decision's value.

### Dice

Two dice unlock 7–12 and increase the probability of central totals, but reduce the frequency of low results. When opponents have strong red cards on 8–10, the second die can have negative expected value. Doubles additionally affect the choice when `temple`, `amusement_park`, or `moving_company` is active.

### Launch Pad and anti-hoarding

The base Launch Pad price is `45 / 38 / 25` when built as the first/second/third landmark. Observatory gives everyone a discount of 5, and Loan Office gives its owner a discount of 2. With both effects, a third-landmark Launch Pad costs `25 - 5 - 2 = 18`; without Loan Office it costs 20.

Rush evaluation is enabled only for a Launch Pad visible on the market. A card absent from the visible reserve does not create a saving plan. Hoarding risk increases with:

- Opponents' `shopping_district` cards on 8–9.
- An `exhibit_hall` an opponent can afford.
- `park`, which equalizes balances.
- A `shopping_district` appearing on the visible market.

An opponent's readiness to build a third landmark or Launch Pad increases that opponent's threat value. Park and Exhibit Hall purchases are executed on clones, so immediate counterattacks use the actual balance changes.

### Airport and Loan Office

Airport makes skipping a purchase for 5 coins a real alternative to a weak card. Loan Office evaluation includes the "only player without landmarks" restriction through the engine's `get_real_price()` and `market.can_build()`, while its future discount has separate value.

## Difficulty

`RandomController(seed=...)` chooses uniformly among legal actions, including skipping, and never deliberately generates an illegal move.

`HeuristicController(noise=...)` adds independent Gaussian noise with zero mean and the specified standard deviation to each action's final utility, then chooses the maximum. Zero noise gives a deterministic strong player; increasing noise gradually weakens selection without replacing the algorithm. `seed` makes each difficulty level reproducible.

## Benchmarking

Run from the repository root:

```bash
PYTHONPATH=mk2ai python3 -m mk2ai.benchmark \
  --jobs 4 --games 4 --seed 20000 \
  --candidate example='{"weights":{"launch_readiness":16}}'
```

Repeat `--candidate` to compare multiple candidates. `--players 2,3,4,5` selects player counts, `--games` sets repetitions per seat and promo mode, and `--output` saves raw observations as JSON. `--baseline` and `--opponents` accept JSON configurations for the baseline champion and the opponent field independently. For example, `--opponents '{"noise":15}'` tests against medium-strength opponents while retaining a hard baseline champion; the `mk2ai.benchmark:random_controller` factory provides a random field.

In each paired match, the candidate and baseline champion occupy the same seat with the same seed and promo setting, while the other players use the baseline. The measured win-rate change is therefore relative to the current controller rather than symmetric self-play.

For every player count, the harness reports win rates, Wilson 95% intervals, and a paired 95% interval for the difference. `nonnegative` requires a non-negative point estimate. `non_inferior` requires the lower bound of the paired interval to be at least `-margin`, where the margin defaults to 0.025. Run final validation on fresh seeds with every player count and both promo modes. The JSON fields `factory` and `kwargs` can select an experimental controller factory accepting a `match_seed` argument.

## Verification

Run from the repository root:

```bash
PYTHONPATH=mk2ai .venv/bin/python -m pytest -q mk2ai/tests
PYTHONPATH=mk2ai .venv/bin/python -m mypy mk2ai/mk2ai --config-file mk2ai/pyproject.toml
```

Coverage includes legal actions of every type, source-state immutability, serialization round trips, independence from deck order, combo evaluation, red-card pressure, Business Center, Moving Company, Airport, Launch Pad discounts, difficulty levels, and complete matches with 2–5 players.

The current fixed suite contains 41 tests. The match test requires at least 13 wins in 16 duels and a lower 95% Wilson bound above 50%.

### Compensation-model benchmark

On `mk2lib` 1.1.3, the corrected compensation model was compared with the previous model using seed 73000 and four repetitions per seat and promo mode:

| Players | Corrected model | Previous model | Paired delta, 95% interval |
| --- | ---: | ---: | ---: |
| 2 | 8/16 | 8/16 | +0.000 [+0.000, +0.000] |
| 3 | 4/24 | 5/24 | -0.042 [-0.123, +0.040] |
| 4 | 18/32 | 17/32 | +0.031 [-0.076, +0.138] |
| 5 | 8/40 | 9/40 | -0.025 [-0.074, +0.024] |

The negative point estimates at 3 and 5 players are observed sample outcomes, not statistically established degradation; both intervals cross zero. This change removes a discrepancy with the rules and is not presented as a strategic improvement. The `horizon` and `launch_readiness` weights remain unchanged because their candidates produced a negative paired estimate for at least one player count on independent seeds. Matches are limited to 5000 actions; exceeding that limit is a test failure.

## Development practices

1. Use `mk2lib` as the sole authority for legality and exact consequences.
2. Check source-state immutability after every new kind of search.
3. Give search only information visible to the player, with separate hidden-information leak tests.
4. Compare controllers on shared seeds while rotating seats, promo settings, and player counts.
5. Report match counts and confidence intervals rather than a single win percentage.
6. Keep scenario tests for synergies separate from long match tests so a loss can be explained through a concrete decision.
7. Measure decision time and maximum match length alongside playing strength.

If static evaluation becomes insufficient, a possible next step is a hybrid: retain exact dice enumeration and perform short rollouts only for a few top purchases with similar utility. Rollouts should sample hidden deck continuations instead of using serialized deck order, and opponents should follow an explicitly specified policy model. The existing `rank_actions()` interface already provides candidates and baseline utility for such an extension.
