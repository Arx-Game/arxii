"""Ask the server every GET it has and look for who is under a mask (#5403).

The routes are read from the URLconf, so a route added later is asked about with no one
adding it to a list. Path and query parameters are filled from the rows that exist: a
``pk`` takes rows of the view's own model, and a query parameter is whatever the view's
own source and filterset read.

Two things join a masked figure to a character, and both are looked for:

* a reply to a request that sent nothing about the character holds the character's name or
  one of their numbers; or
* a reply to a request that sent one of the character's numbers holds something only the
  masked figure in the room carries.

A public page about the character is told apart by one rule: the same row was already
answered by the same route before the mask existed, while the character stood elsewhere.
"""

from __future__ import annotations

from collections import ChainMap, deque
from collections.abc import Generator, Iterator, Mapping
from dataclasses import dataclass, field
from functools import cache
from http import HTTPStatus
import inspect
import json
import re
from typing import Any
from urllib.parse import urlencode

from django.apps import apps
from django.db import DatabaseError, models, transaction
from django.urls import URLPattern, URLResolver, get_resolver
from rest_framework.request import Request
from rest_framework.test import APIClient, APIRequestFactory

from web.api.mixins import ACTING_CHARACTER_HEADER

#: Whole trees that are not the game's pages. Each says why.
SKIPPED_PREFIXES = {
    "admin/": "the Django admin, which only staff can open, and staff are cleared",
    "accounts/": "the sign-in pages of allauth, which read only the caller's own account",
    "api/schema": "the description of the API, written from the code: it holds no row of the game",
}

_MAX_ROWS = 6
_QUERY_READ = re.compile(
    r"(?:query_params|GET|params|data)(?:\.get(?:list)?\(|\[)\s*[\"'](\w+)[\"']"
)
_NAMED_GROUP = re.compile(r"\(\?P<(\w+)>[^)]*\)")
_CONVERTER = re.compile(r"<(?:\w+:)?(\w+)>")


@dataclass(frozen=True)
class Route:
    """One entry of the URLconf: its pattern, the view, and the path with ``{name}`` holes."""

    pattern: str
    callback: Any
    template: str

    @property
    def view(self) -> type | None:
        declared = vars(self.callback)
        return declared.get("cls") or declared.get("view_class")

    @property
    def takes_get(self) -> bool:
        """False where the URLconf already says a GET is "method not allowed"."""
        actions = vars(self.callback).get("actions")  # a viewset's method map
        if actions is not None:
            return "get" in actions
        return self.view is None or hasattr(self.view, "get")

    @property
    def params(self) -> list[str]:
        return re.findall(r"\{(\w+)\}", self.template)


def _walk(patterns: list[Any], prefix: str = "") -> Iterator[tuple[str, URLPattern]]:
    for entry in patterns:
        if isinstance(entry, URLResolver):
            yield from _walk(entry.url_patterns, prefix + str(entry.pattern))
        else:
            yield prefix + str(entry.pattern), entry


def all_routes() -> list[Route]:
    """Every route of the URLconf, less the format-suffix twins and the skipped trees."""
    routes = {}
    for pattern, entry in _walk(get_resolver().url_patterns):
        if "format" in pattern and ("(?P<format>" in pattern or "drf_format_suffix" in pattern):
            continue
        if pattern.startswith(tuple(SKIPPED_PREFIXES)):
            continue
        if pattern.startswith("^(?!"):  # the web app's catch-all page
            template = "/"
        else:
            template = _NAMED_GROUP.sub(r"{\1}", pattern)
            template = _CONVERTER.sub(r"{\1}", template)
            template = "/" + template.replace("^", "").replace("$", "").replace("\\", "")
        routes.setdefault(template, Route(pattern, entry.callback, template))
    return list(routes.values())


@cache
def _declared(thing: type | None) -> Mapping[str, Any]:
    """What a class and its parents declare, by name. Nothing for no class."""
    if thing is None:
        return {}
    return ChainMap(*(dict(vars(parent)) for parent in thing.__mro__))


def query_names(view: type | None) -> tuple[str, ...]:
    """The query parameters the view reads, from its filterset and its own source."""
    if view is None:
        return ()
    names: set[str] = set()
    filterset = _declared(view).get("filterset_class")
    if filterset is not None:
        names.update(filterset.base_filters)
    names.update(_declared(view).get("filterset_fields") or ())
    readers: list[Any] = [klass for klass in view.__mro__ if _is_ours(klass)]
    if filterset is not None:
        readers.append(filterset)
    serializer = _declared(view).get("serializer_class")
    if serializer is not None and _is_ours(serializer):
        readers.append(serializer)
    for reader in readers:
        source = _source_of(reader)
        names.update(_QUERY_READ.findall(source))
        # A view often leaves the reading to a helper of its own module.
        module = inspect.getmodule(reader)
        for name, helper in inspect.getmembers(module, inspect.isfunction):
            if helper.__module__ == reader.__module__ and f"{name}(" in source:
                names.update(_QUERY_READ.findall(_source_of(helper)))
    if _declared(view).get("search_fields"):
        names.add("search")
    return tuple(sorted(names - {"format", "page", "page_size", "cursor", "ordering", "limit"}))


@cache
def _source_of(thing: Any) -> str:
    try:
        return inspect.getsource(thing)
    except (OSError, TypeError):
        return ""


def _is_ours(klass: type) -> bool:
    return klass.__module__.split(".")[0] in {"world", "web", "actions", "flows", "behaviors"}


@dataclass
class Asker:
    """The stranger, and the values they have to fill a request with.

    ``own`` is what a stranger knows about themselves, ``seen`` what the room shows them
    about the figure, ``theirs`` the character's own numbers and name (readable on the
    public pages), and ``named`` extra values by parameter name.
    """

    account: Any
    character_id: int
    own: dict[str, list[Any]]
    seen: dict[str, list[Any]]
    theirs: dict[str, list[Any]]
    named: dict[str, list[Any]] = field(default_factory=dict)


def _rows_of(model: type[models.Model] | None) -> list[Any]:
    if model is None:
        return []
    try:
        with transaction.atomic():
            manager = model._default_manager  # noqa: SLF001
            newest = list(manager.order_by("-pk").values_list("pk", flat=True))
    except (DatabaseError, TypeError, ValueError):
        return []
    # The newest rows are the situation's own; the oldest catch the lookup tables.
    return newest if len(newest) <= _MAX_ROWS else newest[: _MAX_ROWS - 2] + newest[-2:]


@cache
def _models_by_name() -> dict[str, type[models.Model]]:
    found: dict[str, type[models.Model]] = {}
    for model in apps.get_models():
        name = model._meta.model_name  # noqa: SLF001
        if name not in found or model._meta.app_label == "arxii":  # noqa: SLF001
            found[name] = model
    return found


def _model_called(param: str) -> type[models.Model] | None:
    stem = re.sub(r"_(id|pk)$", "", param).replace("_", "")
    return _models_by_name().get(stem)


def _view_model(view: type | None, asker: Asker) -> type[models.Model] | None:
    if view is None:
        return None
    declared = _declared(view)
    queryset = declared.get("queryset")
    if queryset is not None:
        return queryset.model
    for attribute in ("serializer_class", "filterset_class"):
        meta = _declared(declared.get(attribute)).get("Meta")
        model = _declared(meta).get("model")
        if model is not None:
            return model
    try:
        with transaction.atomic():
            instance = view()
            request = Request(APIRequestFactory().get("/"))
            request.user = asker.account
            instance.request, instance.kwargs, instance.args = request, {}, ()
            instance.action, instance.format_kwarg = "retrieve", None
            return instance.get_queryset().model
    except (AssertionError, AttributeError, KeyError, TypeError, ValueError):
        # A view that cannot be asked outside a request has no model to offer.
        return None


def _values_for(name: str, view: type | None, asker: Asker) -> list[Any]:
    """Everything the stranger would put in the parameter ``name``."""
    values: list[Any] = []
    for pool in (asker.named, asker.seen, asker.own):
        values += pool.get(name, [])
    if not values:
        if name in {"pk", "id"}:
            values += _rows_of(_view_model(view, asker))
        else:
            values += _rows_of(_model_called(name))
    if not values:
        values += asker.named.get("*", [])
    values += asker.theirs.get(name, [])
    return list(dict.fromkeys(values))


def requests_for(
    route: Route, asker: Asker, names: tuple[str, ...]
) -> Iterator[tuple[tuple[Any, ...], dict[str, Any]]]:
    """Every request the stranger tries on ``route``: its path values and its query.

    The path takes each value of each hole in turn, the other holes keeping their first, and
    is asked bare. The first path is also asked with every query parameter filled, and then
    alone with each of the character's own values (a second filter would narrow the reply to
    nothing and hide what the number brought up) and with the stranger's second way of naming
    themselves (a ``viewer`` is a character to one page and a roster entry to another).
    """
    values = [_values_for(name, route.view, asker) or [1] for name in route.params]
    first = tuple(choices[0] for choices in values)
    yield first, {}
    for index, choices in enumerate(values):
        for value in choices[1:]:
            yield (*first[:index], value, *first[index + 1 :]), {}
    offered = {name: _values_for(name, route.view, asker) for name in names}
    together = {name: choices[0] for name, choices in offered.items() if choices}
    if together:
        yield first, together
    for name in names:
        for value in (*asker.own.get(name, [])[1:], *asker.theirs.get(name, [])):
            yield first, {name: value}


def names_wanted(body: bytes, asker: Asker) -> set[str]:
    """The query parameters a "bad request" reply asks for."""
    try:
        document = json.loads(body)
    except ValueError:
        return set()
    if not isinstance(document, dict):
        return set()
    wanted = set(document) - {"detail", "error", "errors", "non_field_errors", "status"}
    known = {*asker.own, *asker.seen, *asker.named}
    wanted.update(set(re.findall(r"[a-z_]+", str(document.get("detail", "")))) & known)
    return wanted


def address(route: Route, combo: tuple[Any, ...], query: dict[str, Any]) -> str:
    path = route.template
    for name, value in zip(route.params, combo, strict=True):
        path = path.replace(f"{{{name}}}", str(value), 1)
    return f"{path}?{urlencode(query)}" if query else path


@dataclass(frozen=True)
class Marks:
    """What to look for: numbers matched as whole values, words anywhere in a string."""

    numbers: dict[str, int]
    words: dict[str, str]

    def found_in(self, value: Any) -> list[str]:
        if isinstance(value, bool) or value is None:
            return []
        if isinstance(value, (int, float)):
            return [label for label, number in self.numbers.items() if value == number]
        text = str(value)
        lowered = text.lower()
        found = [label for label, word in self.words.items() if word.lower() in lowered]
        found += [
            label
            for label, number in self.numbers.items()
            if re.search(rf"(?<![0-9]){number}(?![0-9])", text)
        ]
        return found


@dataclass(frozen=True)
class Hit:
    route: str
    url: str
    marks: tuple[str, ...]
    row: str

    def __str__(self) -> str:
        return f"{self.url}\n    route: {self.route}\n    holds: {self.marks}\n    {self.row[:700]}"


def _walk_json(value: Any, row: Any = None) -> Iterator[tuple[Any, Any]]:
    """Every scalar and key in ``value`` with its row: the outermost list element it is in."""
    if isinstance(value, dict):
        for key, inner in value.items():
            yield key, row
            yield from _walk_json(inner, row)
    elif isinstance(value, list):
        for inner in value:
            yield from _walk_json(inner, inner if row is None else row)
    else:
        yield value, row


def rows_holding(body: bytes, content_type: str, marks: Marks) -> dict[str, set[str]]:
    """The rows of a reply that hold a mark, each with the labels it holds."""
    text = body.decode("utf-8", errors="replace")
    found: dict[str, set[str]] = {}
    if "json" in content_type:
        document = json.loads(text)
        for scalar, row in _walk_json(document):
            labels = marks.found_in(scalar)
            if labels:
                key = json.dumps(document if row is None else row, sort_keys=True)
                found.setdefault(key, set()).update(labels)
    else:
        labels = marks.found_in(text)
        if labels:
            found[text] = set(labels)
    return found


@dataclass
class Reply:
    route: Route
    combo: tuple[Any, ...]
    query: dict[str, Any]
    url: str
    status: int
    body: bytes = b""
    content_type: str = ""
    error: str = ""

    @property
    def answered(self) -> bool:
        return HTTPStatus(self.status).is_success

    @property
    def sent(self) -> tuple[Any, ...]:
        return (*self.combo, *self.query.values())

    def rows_holding(self, marks: Marks) -> dict[str, set[str]]:
        if not self.answered:
            return {}
        return rows_holding(self.body, self.content_type, marks)


#: Replies that say the stranger may not read the address.
_REFUSED = frozenset({HTTPStatus.FORBIDDEN, HTTPStatus.NOT_FOUND})

#: What a stranger sends when they have no number or name to send.
_NOBODY_NUMBER = 999_999_999
_NOBODY_NAME = "Nobodyxq"


def _asked_alone(
    reply: Reply,
    combo: tuple[Any, ...],
    query: dict[str, Any],
    refused: set[tuple[Any, ...]],
) -> list[tuple[tuple[Any, ...], dict[str, Any]]]:
    """Note a refused bare address, and give the one-parameter requests to send next."""
    if not query and reply.status in _REFUSED:
        refused.add(combo)
    if len(query) > 1 and not reply.answered and combo not in refused:
        # One parameter can spoil the rest, so each is then asked alone.
        return [(combo, {name: value}) for name, value in query.items()]
    return []


class Sweep:
    """The stranger's client. Nothing a request writes is kept."""

    def __init__(self, asker: Asker) -> None:
        self.asker = asker
        # A broken page, or one whose SQL only Postgres has, answers 500 and the sweep goes on.
        self.client = APIClient(raise_request_exception=False)
        self.client.force_login(asker.account)

    def ask(self, routes: list[Route]) -> Iterator[Reply]:
        """Send every request of every route, and again with what a "bad request" asked for.

        No request is sent twice. Where the bare address is refused (403 or 404), only a
        parameter saying who is asking could lift the refusal, so no other is tried alone.
        """
        for route in routes:
            if route.takes_get:
                yield from self._ask_route(route)

    def _ask_route(self, route: Route) -> Iterator[Reply]:
        names = query_names(route.view)
        sent: set[tuple[Any, ...]] = set()
        refused: set[tuple[Any, ...]] = set()
        while True:
            wanted = yield from self._ask_names(route, names, sent, refused)
            if wanted is None or wanted <= set(names):
                return
            names = tuple(sorted(wanted | set(names)))

    def _ask_names(
        self,
        route: Route,
        names: tuple[str, ...],
        sent: set[tuple[Any, ...]],
        refused: set[tuple[Any, ...]],
    ) -> Generator[Reply, None, set[str] | None]:
        """One pass over a route with these query names.

        Returns the names its "bad request" replies asked for, or None where the route does
        not take a GET.
        """
        wanted: set[str] = set()
        waiting = deque(requests_for(route, self.asker, names))
        while waiting:
            combo, query = waiting.popleft()
            request = (combo, tuple(sorted(query.items())))
            lone = len(query) == 1 and not query.keys() & self.asker.own.keys()
            if request in sent or (combo in refused and lone):
                continue
            sent.add(request)
            reply = self.send(route, combo, query)
            yield reply
            if reply.status == HTTPStatus.METHOD_NOT_ALLOWED:
                return None
            waiting.extend(_asked_alone(reply, combo, query, refused))
            if reply.status == HTTPStatus.BAD_REQUEST:
                wanted |= names_wanted(reply.body, self.asker)
        return wanted

    def ask_nobody(self, reply: Reply, telling: frozenset[Any]) -> Reply:
        """The same request with every value in ``telling`` swapped for one nobody has."""

        def blank(value: Any) -> Any:
            if value not in telling:
                return value
            return _NOBODY_NUMBER if isinstance(value, int) else _NOBODY_NAME

        return self.send(
            reply.route,
            tuple(blank(value) for value in reply.combo),
            {name: blank(value) for name, value in reply.query.items()},
        )

    def send(self, route: Route, combo: tuple[Any, ...], query: dict[str, Any]) -> Reply:
        reply = Reply(route, combo, query, address(route, combo, query), 0)
        headers = {ACTING_CHARACTER_HEADER: str(self.asker.character_id)}
        # The block releases its savepoint after rolling back. A savepoint only rolled back
        # stays open, and Postgres slows with every one nested inside the last.
        with transaction.atomic():
            response = self.client.get(reply.url, headers=headers)
            reply.status = response.status_code
            reply.content_type = response.get("Content-Type", "")
            reply.body = (
                b"".join(response.streaming_content) if response.streaming else response.content
            )
            if response.exc_info:
                reply.error = repr(response.exc_info[1])
            transaction.set_rollback(True)
        return reply
