"""What model calls cost, and the daily spend limit. Prices come from config, never the internet."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal

from agentos.core.config import Price
from agentos.core.models import ModelSpec, Usage
from agentos.core.time import Clock

TOKENS_PER_PRICE_UNIT = 1_000_000
DAY_MS = 86_400_000


def cost_of(prices: Mapping[ModelSpec, Price], spec: ModelSpec, usage: Usage) -> Decimal | None:
    """The dollars one call cost, or None when the model has no price (cost unknown)."""
    price = prices.get(spec)
    if price is None:
        return None
    total = price.input * usage.input_tokens + price.output * usage.output_tokens
    return total / TOKENS_PER_PRICE_UNIT


class SpendMeter:
    """Counts today's spend (the UTC day); with a limit, says if a call may go on."""

    def __init__(
        self,
        prices: Mapping[ModelSpec, Price],
        limit: Decimal | None,
        clock: Clock,
        spent_today: Decimal = Decimal(0),
    ) -> None:
        self._prices = prices
        self._limit = limit
        self._clock = clock
        self._day = self._today()
        self._spent = spent_today

    def _today(self) -> int:
        return self._clock.now().millis // DAY_MS

    def _roll_over(self) -> None:
        if (today := self._today()) != self._day:
            self._day = today
            self._spent = Decimal(0)

    @property
    def spent_today(self) -> Decimal:
        self._roll_over()
        return self._spent

    @property
    def limit_reached(self) -> bool:
        """True when today's spend has reached the limit, so no new task may start."""
        return self._limit is not None and self.spent_today >= self._limit

    def check(self, spec: ModelSpec) -> str | None:
        """Why a call to `spec` must not go ahead, or None when it may."""
        if self.limit_reached:
            return f"today's spend limit of ${self._limit} is reached"
        if self._limit is not None and spec not in self._prices:
            return f"no price for {spec} while a spend limit is set"
        return None

    def record(self, spec: ModelSpec, usage: Usage) -> Decimal | None:
        """Adds one finished call to today's spend and gives its cost (None if unknown)."""
        cost = cost_of(self._prices, spec, usage)
        if cost is not None:
            self._roll_over()
            self._spent += cost
        return cost
