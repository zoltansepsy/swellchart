"""RSS 2.0 and Atom, read with the standard library. A document that declares a document type or
an entity is refused outright, so nothing can expand and nothing outside is read. A broken feed is
not guessed at: it shows as changed."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from xml.parsers import expat

ATOM = "http://www.w3.org/2005/Atom"
MAX_ITEMS, MAX_DEPTH, MAX_FIELD = 200, 50, 20_000
_RSS: Mapping[str, str] = {n: n for n in ("title", "link", "guid", "pubDate", "description")}
_ATOM: Mapping[str, str] = {
    f"{ATOM}}}{n}": n for n in ("title", "id", "published", "updated", "summary")
}


class FeedUnreadableError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class RawItem:
    """An item's fields as the feed gave them: not cleaned, not trusted."""

    key: str
    title: str
    link: str
    published: str
    summary: str


class _Reader:
    """Collects the wanted fields that sit directly in an item. Everything else (media:title,
    dc:description, content:encoded, Atom's content) is never kept."""

    def __init__(self) -> None:
        self.items: list[dict[str, str]] = []
        self._path: list[str] = []
        self._names: Mapping[str, str] | None = None
        self._item: dict[str, str] | None = None
        self._at = 0  # the depth of the open item
        self._field: str | None = None
        self._text: list[str] = []
        self._size = 0

    def start(self, name: str, attrs: dict[str, str]) -> None:
        self._path.append(name)
        depth = len(self._path)
        if depth > MAX_DEPTH:
            raise FeedUnreadableError("nested too deeply")
        if depth == 1:
            if name == "rss":
                self._names = _RSS
            elif name == f"{ATOM}}}feed":
                self._names = _ATOM
            else:
                raise FeedUnreadableError("neither RSS nor Atom")
            return
        if self._names is None:
            return
        if self._item is None:
            item = ["channel", "item"] if self._names is _RSS else [f"{ATOM}}}entry"]
            if self._path[1:] == item and len(self.items) < MAX_ITEMS:
                self._item, self._at = {}, depth
        elif depth == self._at + 1:
            if self._names is _ATOM and name == f"{ATOM}}}link":
                if attrs.get("rel", "alternate") == "alternate":
                    self._item.setdefault("link", attrs.get("href", ""))
            elif (field := self._names.get(name)) is not None and field not in self._item:
                self._field, self._text, self._size = field, [], 0

    def data(self, text: str) -> None:
        if self._field is not None and self._size < MAX_FIELD:
            self._text.append(text)
            self._size += len(text)

    def end(self, name: str) -> None:
        depth = len(self._path)
        if self._item is not None:
            if depth == self._at + 1 and self._field is not None:
                self._item[self._field] = "".join(self._text)[:MAX_FIELD]
                self._field = None
            elif depth == self._at:
                self.items.append(self._item)
                self._item = None
        self._path.pop()


def _refuse(*_: object) -> None:
    raise FeedUnreadableError("declares a document type or an entity")


def parse_feed(body: bytes) -> list[RawItem]:
    reader = _Reader()
    parser = expat.ParserCreate(namespace_separator="}")
    parser.buffer_text = True
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    parser.StartDoctypeDeclHandler = _refuse
    parser.EntityDeclHandler = _refuse
    parser.StartElementHandler, parser.EndElementHandler = reader.start, reader.end
    parser.CharacterDataHandler = reader.data
    try:
        parser.Parse(body, True)
    except FeedUnreadableError:
        raise
    except (expat.ExpatError, LookupError, ValueError) as exc:
        # expat's message names a line and a column, never the feed's text.
        raise FeedUnreadableError("not well-formed XML") from exc
    return [
        RawItem(
            key=i.get("guid") or i.get("id") or "",
            title=i.get("title", ""),
            link=i.get("link", ""),
            published=i.get("pubDate") or i.get("published") or i.get("updated") or "",
            summary=i.get("description") or i.get("summary") or "",
        )
        for i in reader.items
    ]
