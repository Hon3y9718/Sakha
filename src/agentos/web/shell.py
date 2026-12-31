"""The shell every web page sits in: the sidebar or rail, the top bar and the optional panels."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

from starlette.responses import HTMLResponse

from agentos.cli.format import REQUEST_CHARS
from agentos.core.approval import ApprovalRequest
from agentos.core.devices import CHARACTERS as CHARACTERS
from agentos.core.devices import LAYOUTS as LAYOUTS
from agentos.core.devices import MODES as MODES
from agentos.core.devices import THEMES as THEMES
from agentos.core.ids import TaskId, UserId
from agentos.core.task import Cancelled, Failed, Running, Succeeded, Task
from agentos.core.time import Clock
from agentos.server.metrics import DAY_MS, Observer, PendingList, spend_text
from agentos.server.tasks import TaskReader
from agentos.store.devices import Device
from agentos.web.app import page
from agentos.web.render import EMPTY, Fragment, join, render

if TYPE_CHECKING:
    from agentos.web.pages import StatusInfo

RECENT_TASKS = 15
DEFAULT_ASSISTANT = "AgentOS"


@dataclass(frozen=True, slots=True)
class Look:
    """How a device wants its pages to look."""

    theme: str = "concierge"
    mode: str = "system"
    layout: str = "sidebar"
    assistant: str = DEFAULT_ASSISTANT
    character: str = "clay"

    @classmethod
    def of(cls, device: Device) -> Look:
        """The look a device saved."""
        return cls(
            device.theme, device.mode, device.layout, device.assistant_name, device.character
        )


# the page names that have a link of their own in the shell, and which link that is
_CURRENT = {
    "home": "new",
    "chat": "new",
    "approvals": "approvals",
    "devices": "devices",
    "status": "status",
    "history": "history",
    "logs": "logs",
    "account": "account",
    "theme": "theme",
    "assistant": "assistant",
    "signout": "signout",
}
# the links the rail has; the drawer behind its Chats pill marks the others
_RAIL_KEYS = frozenset({"new", "approvals", "history", "devices", "status", "logs", "account"})
_CURRENT_ATTRIBUTE = Fragment(' aria-current="page"')
_NAME = "Agent<b>OS</b>"
_MENU = (
    ("account", "/account", "Account"),
    ("devices", "/devices", "Devices"),
    ("status", "/status", "Status"),
    ("logs", "/logs", "Logs"),
    ("history-menu", "/history", "History"),  # All tasks is the current History link
    ("theme", "/settings/theme", "Theme"),
    ("assistant", "/settings/assistant", "Assistant"),
)
_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="{}"/></svg>'
_RAIL = (
    ("new", "/", "New task", "M12 5v14M5 12h14"),
    ("search", "/history", "Search", "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM20 20l-4-4"),
    (
        "approvals",
        "/approve",
        "Waiting for you",
        "M12 3a6 6 0 0 0-6 6v4l-2 3h16l-2-3V9a6 6 0 0 0-6-6zM10 20h4",
    ),
    ("history", "/history", "History", "M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16zM12 8v4l3 2"),
    ("devices", "/devices", "Devices", "M4 5h16v10H4zM9 19h6M12 15v4"),
    ("status", "/status", "Status", "M3 12h4l3-7 4 14 3-7h4"),
    ("logs", "/logs", "Logs", "M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01"),
)
_ACCOUNT_ICON = "M12 4a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM5 20a7 7 0 0 1 14 0"


def character(look: Look, pose: str = "", *, bob: bool = False) -> Fragment:
    """The assistant's character in a pose (`thinking`, `waiting`, `done`, `refused`, `lost`),
    or nothing at all for a device that chose no character."""
    if look.character == "none":
        return EMPTY
    classes = " ".join(c for c in ("char", pose, "bob" if bob else "") if c)
    return render("char", classes=classes)


def money(amount: Decimal) -> str:
    """Dollars as the pages show them."""
    return f"${amount:.2f}"


def tokens_today(tokens: int, budget: int | None) -> str:
    """Today's tokens as the pages show them, against the daily budget when there is one."""
    return f"{tokens} tokens today" + ("" if budget is None else f" of {budget}")


def shortened(text: str) -> str:
    """A task's request as a title: cut after `REQUEST_CHARS` characters."""
    return text[:REQUEST_CHARS] + "\u2026" if len(text) > REQUEST_CHARS else text


def _state(task: Task) -> tuple[str, str]:
    """The status dot style and the word for a task's state."""
    match task.status:
        case Running():
            return "run", "Running"
        case Succeeded():
            return "", "Done"
        case Failed():
            return "stop", "Failed"
        case Cancelled():
            return "idle", "Cancelled"


class Shell:
    """Builds whole pages: the same sidebar, top bar and look around each page's own content."""

    def __init__(
        self,
        tasks: TaskReader,
        user: UserId,
        pending: PendingList,
        observer: Observer,
        status: StatusInfo,
        clock: Clock,
    ) -> None:
        self._tasks = tasks
        self._user = user
        self._pending = pending
        self._observer = observer
        self._status = status
        self._clock = clock

    @property
    def status(self) -> StatusInfo:
        """The settings the status page shows."""
        return self._status

    def sandbox_works(self) -> bool:
        """Whether the shell sandbox works, by the server's own figures."""
        return self._observer.collect().sandbox_works

    def page(
        self,
        device: Device | None,
        title: str,
        name: str,
        main: Fragment,
        status: int = 200,
        *,
        look: Look | None = None,
        task: TaskId | None = None,
        panel: Fragment | None = None,
        sheet: Fragment = EMPTY,
    ) -> HTMLResponse:
        """A page titled "<title> - AgentOS". Without a device it is the bare shell: the default
        look and nothing but the page, so nothing of the user's is shown before sign-in.

        `name` says which page it is, and `task` which task a task page shows; the link for that
        page is marked as current. `panel` is the details panel, `sheet` a dialog over the page.
        """
        look = Look() if device is None else look or Look.of(device)
        if name == "message":  # every notice and error page shows the lost pose
            pose = EMPTY if look.character == "none" else render("shell_lost")
            main = render("shell_error", pose=pose, main=main)
        if device is None:
            body = render("shell_bare", main=main)
        else:
            body = self._app(device, look, title, name, main, task, panel, sheet)
        document = render(
            "shell",
            theme=look.theme,
            mode=look.mode,
            title=f"{title} - AgentOS",
            page=name,
            body=body,
        )
        return page(document, status)

    def _app(
        self,
        device: Device,
        look: Look,
        title: str,
        name: str,
        main: Fragment,
        task: TaskId | None,
        panel: Fragment | None,
        sheet: Fragment,
    ) -> Fragment:
        current = f"task:{task}" if name == "task" and task else _CURRENT.get(name, "")
        waiting = self._pending.pending()
        rail = look.layout == "rail"

        def mark(key: str) -> Fragment:
            shown = key == current and not (rail and key in _RAIL_KEYS)
            return _CURRENT_ATTRIBUTE if shown else EMPTY

        side = self._side(device, look, waiting, current, mark)
        if rail:
            side = join([side, self._rail(waiting, current)])
        return render(
            "shell_app",
            layout=" rail" if rail else "",
            side=side,
            top=self._top(look, title, panel is not None),
            main=main,
            panel=EMPTY if panel is None else render("shell_panel", panel=panel),
            sheet=sheet,
            # A dialog is open: keyboard and screen readers stay inside it.
            inert=Fragment(" inert") if sheet else EMPTY,
        )

    def _top(self, look: Look, title: str, details: bool) -> Fragment:
        figures = self._observer.collect()
        info = self._status
        shown: list[str] = []
        if info.daily_limit is not None or figures.spend_today or figures.unpriced_today:
            today = spend_text(figures.spend_today, figures.unpriced_today)
            if info.daily_limit is not None and not figures.unpriced_today:
                today += f" of {money(info.daily_limit)}"
            shown.append(f"{today} today")
        shown.append(tokens_today(figures.tokens_today, info.token_budget))
        toggles = "shell_chats" if look.layout == "rail" else "shell_toggles"
        return render(
            "shell_top",
            toggles=render(toggles),
            title=title,
            model=self._status.model,
            spend=" \u00b7 ".join(shown),
            details=render("shell_details") if details else EMPTY,
        )

    def _side(
        self,
        device: Device,
        look: Look,
        waiting: tuple[ApprovalRequest, ...],
        current: str,
        mark: Callable[[str], Fragment],
    ) -> Fragment:
        pinned = {request.task for request in waiting}
        recent = [t for t in self._tasks.recent(self._user, RECENT_TASKS) if t.id not in pinned]
        today = self._clock.now().millis // DAY_MS
        groups: dict[str, list[Fragment]] = {"Today": [], "Yesterday": [], "Earlier": []}
        for task in recent:
            age = today - task.created_at.millis // DAY_MS
            group = "Today" if age <= 0 else "Yesterday" if age == 1 else "Earlier"
            dot, word = _state(task)
            groups[group].append(
                self._item(f"/task/{task.id}", dot, word, task.input, mark(f"task:{task.id}"))
            )
        menu = [
            render("shell_menu_item", href=href, label=label, current=mark(key))
            for key, href, label in _MENU
        ]
        menu.append(Fragment("<li><hr></li>"))
        menu.append(
            render("shell_menu_item", href="/signout", label="Sign out", current=mark("signout"))
        )
        return render(
            "shell_side",
            logo=self._logo(look),
            new=mark("new"),
            pin=self._pin(waiting, mark("approvals")),
            groups=join(
                render("shell_group", name=name, items=join(items))
                for name, items in groups.items()
                if items
            ),
            all=mark("history"),
            initial=device.name[:1].upper(),
            name=device.name,
            menu=join(menu),
        )

    def _item(self, href: str, dot: str, word: str, text: str, current: Fragment) -> Fragment:
        return render(
            "shell_item", href=href, current=current, dot=dot, state=word, title=shortened(text)
        )

    def _pin(self, waiting: tuple[ApprovalRequest, ...], current: Fragment) -> Fragment:
        if not waiting:
            return render("shell_approvals", current=current)
        items: list[Fragment] = []
        for number, request in enumerate(waiting):
            task = self._tasks.get(self._user, request.task)
            text = request.tool if task is None else task.input
            items.append(
                self._item("/approve", "wait", "Waiting", text, current if number == 0 else EMPTY)
            )
        return render("shell_pin", count=str(len(waiting)), items=join(items))

    def _logo(self, look: Look) -> Fragment:
        return render(
            "shell_logo",
            character=EMPTY if look.character == "none" else render("shell_char"),
            name=Fragment(_NAME) if look.assistant == DEFAULT_ASSISTANT else look.assistant,
        )

    def _rail(self, waiting: tuple[ApprovalRequest, ...], current: str) -> Fragment:
        links: list[Fragment] = []
        for key, href, label, path in (*_RAIL, ("account", "/account", "Account", _ACCOUNT_ICON)):
            badge = EMPTY
            if key == "approvals" and waiting:
                label = f"{label}, {len(waiting)}"
                badge = render("shell_rail_count", count=str(len(waiting)))
            links.append(
                render(
                    "shell_rail_link",
                    href=href,
                    current=_CURRENT_ATTRIBUTE if key == current else EMPTY,
                    label=label,
                    icon=Fragment(_ICON.format(path)),
                    badge=badge,
                )
            )
        return render("shell_rail", links=join(links))
