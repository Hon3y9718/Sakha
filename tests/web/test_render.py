"""Acceptance tests for how pages are rendered (docs/PLAN.md, WEB 8)."""

from html.parser import HTMLParser

from hypothesis import given, settings
from hypothesis import strategies as st

from agentos.core.escape import escape_for_display
from agentos.web.render import EMPTY, render

Attrs = tuple[tuple[str, str | None], ...]


class Parsed(HTMLParser):
    """What a browser would build from a page: elements, attributes and the text of each."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.elements: list[tuple[str, Attrs]] = []
        self.text: dict[str, str] = {}
        self.page_attribute: str | None = None
        self._open: list[str] = []
        self.feed(page)
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # The attribute we vary is compared by value in the test; the structure ignores it.
        self.page_attribute = dict(attrs).get("data-page", self.page_attribute)
        self.elements.append((tag, tuple((n, None if n == "data-page" else v) for n, v in attrs)))
        self._open.append(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag in self._open:
            while self._open.pop() != tag:
                pass

    def handle_data(self, data: str) -> None:
        if self._open:
            self.text[self._open[-1]] = self.text.get(self._open[-1], "") + data


def frame(title: str, page: str) -> str:
    return render("frame", title=title, page=page, main=EMPTY)


@settings(max_examples=300)
@given(st.text())
def test_web_8_any_text_keeps_the_page_structure_and_shows_what_the_terminal_shows(
    text: str,
) -> None:
    hostile = Parsed(frame(text, text))
    plain = Parsed(frame("word", "word"))
    assert hostile.elements == plain.elements
    assert hostile.text.get("title", "") == escape_for_display(text)
    assert hostile.page_attribute == escape_for_display(text)


def test_web_8_markup_in_a_value_is_text_and_a_rendered_fragment_is_not_escaped_again() -> None:
    inner = frame("<script>x</script>", '"><b')
    assert Parsed(inner).text["title"] == "<script>x</script>"
    nested = Parsed(render("frame", title="t", page="p", main=inner))
    tags = [tag for tag, _ in nested.elements]
    assert tags.count("html") == 2  # the inner page is markup, not shown as text
    assert "b" not in tags
    assert tags.count("script") == 2  # one in each frame, none from the text
