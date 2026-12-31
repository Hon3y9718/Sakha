"""Runs the onboarding screens headless, pressing scripted keys, the way a user would."""

import asyncio
from collections.abc import Sequence

from textual.app import App


class ScriptedKeys:
    """Stands in for the terminal: each screen that opens gets the next list of keys."""

    def __init__(self, *screens: Sequence[str]) -> None:
        self.screens = list(screens)
        self.opened: list[str] = []

    def __call__(self, app: App[str | None]) -> str | None:
        self.opened.append(type(app).__name__)
        keys = self.screens.pop(0)

        async def play() -> str | None:
            async with app.run_test(size=(100, 30)) as pilot:
                await pilot.press(*keys)
            return app.return_value

        return asyncio.run(play())
