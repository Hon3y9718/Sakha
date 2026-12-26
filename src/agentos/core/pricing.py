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
    """Counts today's spend and tokens (the UTC day); with a cap set, says if a call may go on."""

    def __init__(
        self,
        prices: Mapping[ModelSpec, Price],
        limit: Decimal | None,
        clock: Clock,
        spent_today: Decimal = Decimal(0),
        token_budget: int | None = None,
        tokens_today: int = 0,
    ) -> None:
        self._prices = prices
        self._limit = limit
        self._clock = clock
        self._day = self._today()
        self._spent = spent_today
        self._token_budget = token_budget
        self._tokens = tokens_today

    def _today(self) -> int:
        return self._clock.now().millis // DAY_MS

    def _roll_over(self) -> None:
        if (today := self._today()) != self._day:
            self._day = today
            self._spent = Decimal(0)
            self._tokens = 0

    @property
    def spent_today(self) -> Decimal:
        self._roll_over()
        return self._spent

    @property
    def tokens_today(self) -> int:
        self._roll_over()
        return self._tokens

    @property
    def limit_reason(self) -> str | None:
        """Why no new task may start (tokens or spend at their cap), or None when one may."""
        if self._token_budget is not None and self.tokens_today >= self._token_budget:
            return f"today's token budget of {self._token_budget} tokens is reached"
        if self._limit is not None and self.spent_today >= self._limit:
            return "today's spend limit is reached"
        return None

    @property
    def limit_reached(self) -> bool:
        """True when today's tokens or spend have reached their cap, so no new task may start."""
        return self.limit_reason is not None

    def check(self, spec: ModelSpec) -> str | None:
        """Why a call to `spec` must not go ahead, or None when it may."""
        if self._token_budget is not None and self.tokens_today >= self._token_budget:
            return self.limit_reason
        if self._limit is not None and self.spent_today >= self._limit:
            return f"today's spend limit of ${self._limit} is reached"
        if self._limit is not None and spec not in self._prices:
            return (
                f"no price for {spec} while a spend limit is set: add its input and output "
                "prices under [prices] or remove server.daily_spend_limit_usd"
            )
        return None

    def record(self, spec: ModelSpec, usage: Usage) -> Decimal | None:
        """Adds one finished call to today's tokens and spend; gives its cost (None if unknown)."""
        cost = cost_of(self._prices, spec, usage)
        self._roll_over()
        self._tokens += usage.input_tokens + usage.output_tokens
        if cost is not None:
            self._spent += cost
        return cost
