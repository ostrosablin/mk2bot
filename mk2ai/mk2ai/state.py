from __future__ import annotations

from dataclasses import dataclass

from mk2lib.game import MachiKoroGame


@dataclass(frozen=True, slots=True)
class PublicMarket:
    establishment_counts: dict[str, int]
    landmark_names: frozenset[str]

    @classmethod
    def from_game(cls, game: MachiKoroGame) -> PublicMarket:
        if game.market is None:
            return cls({}, frozenset())
        counts = {
            name: card.quantity
            for market in (game.market.dealt_low, game.market.dealt_high)
            for name, card in market.items()
        }
        return cls(counts, frozenset(game.market.dealt_landmarks))

    def after_build(self, card_name: str | None) -> PublicMarket:
        if card_name is None:
            return self
        counts = dict(self.establishment_counts)
        if card_name in counts:
            if counts[card_name] <= 1:
                counts.pop(card_name)
            else:
                counts[card_name] -= 1
        return PublicMarket(counts, self.landmark_names - {card_name})
