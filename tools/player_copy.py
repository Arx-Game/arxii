"""Find the strings a player reads, in Python game code and in the React client.

One extractor shared by three tools, so they all agree on what "player text" is:

- ``tools/lint_player_copy.py``: the pre-commit hook that flags the mechanical
  shapes (a comma in a short line, service-desk phrases, a trailing participle).
- ``tools/player_copy_review.py``: lists a diff's new or changed player strings
  as a review table for the owner's Claude Doc.
- ``.github/workflows/player-copy-review.yml``: runs that script on every PR and
  hands the table to ``tools/agents/player-copy-reviewer.md``.

The owner reads only text PLAYERS see (2026-12-10): "I only care about players
seeing 'slop' enough to stop a PR." Admin, staff-only and GM-tooling paths are
excluded by name in ``EXCLUDED_PATH_PATTERNS``; the rest is in scope.

What counts as a player string:

- Python (``src/``, parsed with ``ast``): a string literal or f-string passed to a
  delivery call (``msg``, ``msg_contents``, ``send_narrative_message``, any
  ``narrate*`` or ``broadcast*`` function, ``create_interaction``,
  ``record_interaction``, ``CommandError``, any ``*Result`` such as
  ``ActionResult``), any ``user_message=`` keyword, a ``user_message = "..."``
  assignment (the class-level refusal on an exception), and a module constant
  that a delivery call sends or whose name ends in ``_MESSAGE``, ``_LINE``,
  ``_TEXT`` and the like (``PY_TEXT_CONSTANT``), recorded where it is written.
  The help of a command (#5628): the docstring of a class in ``src/commands/``
  that sets ``key``, which ``help <key>`` prints under the usage lines. It is one
  string of kind ``help:<key>``; the review table lists it, and the commit hook's
  short-line rules skip it, because help is prose.
- TSX (``frontend/src``, scanned): JSX text between tags, string props a user
  sees (``label``, ``placeholder``, ``aria-label``, ``title``, ``description`` and
  their ``*Label``/``*Text``/``*Message`` cousins), the same keys in an object
  literal (``{ label: 'Mood' }``, the rows of a menu or select), and the text of
  ``toast(...)`` calls. ``.ts`` files contribute only their toast calls.

The scanners are heuristic on purpose: the CI reviewer and the owner read the
output, so a missed string costs one review row and a stray one costs one glance.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import PurePosixPath
import re

# Paths whose text only staff, admins or GMs read. Matched against a repo-relative
# POSIX path. Anything not listed here is treated as player-facing.
EXCLUDED_PATH_PATTERNS: tuple[str, ...] = (
    # Tests, migrations, seeds and tooling never show text to a player.
    r"(^|/)tests?/",
    r"(^|/)__tests__/",
    r"(^|/)test_[^/]*\.py$",
    r"\.test\.tsx?$",
    r"(^|/)migrations/",
    r"(^|/)factories\.py$",
    r"(^|/)management/",
    r"(^|/)seeds?/",
    r"^src/(cli|core_management|server|integration_tests)/",
    r"^frontend/src/generated/",
    # Django admin and the staff builders under it.
    r"(^|/)admin(\.py|_utils\.py|/)",
    r"^src/web/admin/",
    # Staff and GM tooling, by app or folder.
    r"^src/world/(gm|staff_inbox)/",
    r"^frontend/src/(staff|gm|gm-adjudication|story-builder|world-builder|flows-builder|diagnostics)/",
    # Staff and GM commands and components, by file name.
    r"^src/commands/(gm_[^/]*|gmtrust|species_gm|gemit)\.py$",
    r"(^|/)(Staff|GM|Gm|Admin)[A-Z][^/]*\.tsx?$",
    r"(^|/)[^/]*(Admin|staff)[^/]*\.tsx?$",
)
_EXCLUDED = re.compile("|".join(EXCLUDED_PATH_PATTERNS))


def is_player_facing_path(path: str) -> bool:
    """True when ``path`` is game code whose strings a player may read."""
    posix = PurePosixPath(path).as_posix()
    if _EXCLUDED.search(posix):
        return False
    if posix.startswith("src/") and posix.endswith(".py"):
        return True
    return posix.startswith("frontend/src/") and posix.endswith((".tsx", ".ts"))


@dataclass(frozen=True)
class PlayerString:
    """One string a player reads, and where it comes from."""

    path: str
    line: int
    end_line: int
    function: str
    text: str
    kind: str
    placeholders: tuple[str, ...] = field(default=())


# A code value, not prose: "combat", "say", "room_state", "pose:emit".
_CODE_VALUE = re.compile(r"^[a-z0-9_.:/-]*$")
_PLACEHOLDER = re.compile(r"\{[^{}]*\}|%\([a-z_]+\)[sd]|%[sd]")


def placeholders_in(text: str) -> tuple[str, ...]:
    """The ``{name}`` / ``%s`` slots in a rendered string, in order, once each."""
    seen: list[str] = []
    for match in _PLACEHOLDER.findall(text):
        if match not in seen:
            seen.append(match)
    return tuple(seen)


def is_prose(text: str) -> bool:
    """True when ``text`` has words a player reads, not a code value or a bare slot."""
    stripped = text.strip()
    if not stripped or _CODE_VALUE.match(stripped):
        return False
    return bool(re.search(r"[A-Za-z]{2}", _PLACEHOLDER.sub("", stripped)))


# --------------------------------------------------------------------------- Python

PY_SINK_CALLS = frozenset(
    {
        "msg",
        "msg_contents",
        "send_narrative_message",
        "send_message",
        "send_messages",
        "create_interaction",
        "record_interaction",
        "CommandError",
    }
)
PY_SINK_PREFIXES = ("narrate", "broadcast")
# Keyword arguments of a delivery call that carry text (others carry codes and flags).
PY_TEXT_KWARGS = frozenset(
    {
        "text",
        "message",
        "content",
        "user_message",
        "body",
        "line",
        "narration",
        "player_message",
        "refusal",
    }
)


def _call_name(node: ast.Call) -> str:
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return ""


def _is_sink(name: str) -> bool:
    # ``*Result``: an action's outcome (``ActionResult(message=...)``) is what the
    # web client and telnet both show the actor.
    return name in PY_SINK_CALLS or name.startswith(PY_SINK_PREFIXES) or name.endswith("Result")


def _slot(node: ast.AST) -> str:
    return "{" + ast.unparse(node) + "}"


def _render_fstring(node: ast.JoinedStr) -> str:
    parts: list[str] = []
    for value in node.values:
        if isinstance(value, ast.Constant):
            parts.append(str(value.value))
        elif isinstance(value, ast.FormattedValue):
            parts.append(_slot(value.value))
    return "".join(parts)


def _render(node: ast.AST) -> Iterator[str]:
    """Yield the player text an expression builds, with ``{expr}`` for each slot."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        yield node.value
    elif isinstance(node, ast.JoinedStr):
        yield _render_fstring(node)
    elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = next(_render(node.left), _slot(node.left))
        right = next(_render(node.right), _slot(node.right))
        yield left + right
    elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
        # "text %s" % value
        yield from _render(node.left)
    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        if node.func.attr == "format":
            yield from _render(node.func.value)
    elif isinstance(node, ast.IfExp):
        yield from _render(node.body)
        yield from _render(node.orelse)
    elif isinstance(node, ast.Tuple) and node.elts:
        # Evennia's msg(text=("line", {...options})).
        yield from _render(node.elts[0])


# A module constant named like player text: ``STUDY_WHOM_MESSAGE = "..."``. Often
# imported and sent from another module, so it is collected where it is written.
PY_TEXT_CONSTANT = re.compile(
    r"^_?[A-Z][A-Z0-9_]*_(MESSAGE|LINE|TEXT|REFUSAL|PROMPT|LABEL|ERROR|HINT|WARNING)S?$"
)


def _module_strings(tree: ast.Module) -> dict[str, ast.expr]:
    """Module-level ``NAME = <string>`` assignments, by name."""
    found: dict[str, ast.expr] = {}
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else []
        if isinstance(node, ast.AnnAssign) and node.value is not None:
            targets = [node.target]
        value = node.value if isinstance(node, (ast.Assign, ast.AnnAssign)) else None
        if value is None or not isinstance(value, (ast.Constant, ast.JoinedStr)):
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                found[target.id] = value
    return found


COMMANDS_FOLDER = "src/commands/"
HELP_KIND_PREFIX = "help:"


def _command_key(node: ast.ClassDef) -> str | None:
    """The word a player types for a command class: its class-level ``key = "..."``."""
    for statement in node.body:
        if isinstance(statement, ast.Assign):
            targets: list[ast.expr] = statement.targets
        elif isinstance(statement, ast.AnnAssign):
            targets = [statement.target]
        else:
            continue
        value = statement.value
        named_key = any(isinstance(target, ast.Name) and target.id == "key" for target in targets)
        if named_key and isinstance(value, ast.Constant) and isinstance(value.value, str):
            return value.value
    return None


# A line break inside a paragraph of help: the next line is neither blank, indented
# (an example) nor a list item. The help command wraps the paragraph itself.
_WRAPPED_LINE = re.compile(r"(?<=\S)\n(?=[^\s*-])")


class _PythonCollector(ast.NodeVisitor):
    def __init__(self, path: str, constants: dict[str, ast.expr]) -> None:
        self.path = path
        self.constants = constants
        self.scope: list[str] = []
        self.found: list[PlayerString] = []

    def _add_sent(self, expr: ast.expr, kind: str) -> None:
        """Record a sent value; a module constant is recorded where it is written."""
        if isinstance(expr, ast.Name) and expr.id in self.constants:
            saved, self.scope = self.scope, []
            self._add(self.constants[expr.id], kind)
            self.scope = saved
        else:
            self._add(expr, kind)

    def _add(self, expr: ast.expr, kind: str) -> None:
        for text in _render(expr):
            if not is_prose(text):
                continue
            self.found.append(
                PlayerString(
                    path=self.path,
                    line=expr.lineno,
                    end_line=expr.end_lineno or expr.lineno,
                    function=".".join(self.scope) or "<module>",
                    text=text,
                    kind=kind,
                    placeholders=placeholders_in(text),
                )
            )

    def _scoped(self, node: ast.AST, name: str) -> None:
        self.scope.append(name)
        self.generic_visit(node)
        self.scope.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._scoped(node, node.name)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._scoped(node, node.name)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._add_help(node)
        self._scoped(node, node.name)

    def _add_help(self, node: ast.ClassDef) -> None:
        """Record a command's help: the docstring ``help <key>`` prints for a player."""
        if not self.path.startswith(COMMANDS_FOLDER):
            return
        key = _command_key(node)
        text = ast.get_docstring(node)
        if key is None or not text or not is_prose(text):
            return
        written = node.body[0]
        self.found.append(
            PlayerString(
                path=self.path,
                line=written.lineno,
                end_line=written.end_lineno or written.lineno,
                function=node.name,
                text=_WRAPPED_LINE.sub(" ", text),
                kind=f"{HELP_KIND_PREFIX}{key}",
            )
        )

    def visit_Call(self, node: ast.Call) -> None:
        name = _call_name(node)
        if _is_sink(name):
            for arg in node.args:
                self._add_sent(arg, name)
            for keyword in node.keywords:
                if keyword.arg in PY_TEXT_KWARGS:
                    self._add_sent(keyword.value, name)
        else:
            for keyword in node.keywords:
                if keyword.arg == "user_message":
                    self._add_sent(keyword.value, "user_message")
        self.generic_visit(node)

    def _visit_assign_target(self, target: ast.expr, value: ast.expr | None) -> None:
        if value is None:
            return
        name = (
            target.id
            if isinstance(target, ast.Name)
            else target.attr
            if isinstance(target, ast.Attribute)
            else ""
        )
        if name == "user_message":
            self._add_sent(value, "user_message")
        elif not self.scope and PY_TEXT_CONSTANT.match(name):
            self._add(value, "constant")

    def visit_Assign(self, node: ast.Assign) -> None:
        for target in node.targets:
            self._visit_assign_target(target, node.value)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        self._visit_assign_target(node.target, node.value)
        self.generic_visit(node)


def extract_python(source: str, path: str) -> list[PlayerString]:
    """Every player string in a Python module, in source order."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    collector = _PythonCollector(path, _module_strings(tree))
    collector.visit(tree)
    unique = {(s.line, s.text): s for s in collector.found}
    return sorted(unique.values(), key=lambda s: (s.line, s.text))


# ------------------------------------------------------------------------------ TSX

# Props whose string value a user reads. Matched against the full prop name.
TSX_TEXT_PROP = re.compile(
    r"^(aria-label|alt|label|placeholder|title|subtitle|description|heading|hint|"
    r"tooltip|caption|message|note|helperText|emptyText|emptyMessage|confirmText|"
    r"cancelText|[a-zA-Z]+(Label|Text|Message|Title|Description|Placeholder|Hint))$"
)
_TAG_OPEN = re.compile(
    # A closing tag (never a generic), or an opening tag not glued to a name (`Array<T>`).
    r"<(/)(?:[A-Za-z][\w.-]*)?\s*(?=>)|(?<![\w$.)\]])<(?:[A-Za-z][\w.-]*(?=[\s/>])|(?=>))"
)
_OBJECT_TEXT_KEY = re.compile(
    r"(?<![\w$.])(label|title|description|placeholder|hint|heading|subtitle|caption|"
    r"tooltip|emptyText|emptyMessage)\s*:\s*(?=[\"'`])"
)
_TOAST = re.compile(r"\btoast(?:\.(?:error|success|warning|info|message|loading))?\(")
_STRING_LITERAL = re.compile(r"\"((?:[^\"\\\n]|\\.)*)\"|'((?:[^'\\\n]|\\.)*)'|`((?:[^`\\]|\\.)*)`")
_FUNCTION_DECL = re.compile(
    r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?"
    r"(?:function\s+([A-Za-z_$][\w$]*)|(?:const|let)\s+([A-Za-z_$][\w$]*)\s*[=:])"
)
_CODE_SMELL = re.compile(r"=>|&&|\|\||===|!==|\?\.|`|^\s*(null|undefined|true|false)\s*$")


def _blank_comments(source: str) -> str:
    """Replace comments with spaces, keeping every newline and offset."""
    out = list(source)
    i, n = 0, len(source)
    while i < n:
        two = source[i : i + 2]
        if two == "/*":
            end = source.find("*/", i + 2)
            end = n if end == -1 else end + 2
            for j in range(i, end):
                if out[j] != "\n":
                    out[j] = " "
            i = end
        elif two == "//" and (i == 0 or source[i - 1] != ":"):
            end = source.find("\n", i)
            end = n if end == -1 else end
            for j in range(i, end):
                out[j] = " "
            i = end
        elif source[i] in "\"'`":
            match = _STRING_LITERAL.match(source, i)
            i = match.end() if match else i + 1
        else:
            i += 1
    return "".join(out)


def _matching(source: str, start: int, open_ch: str, close_ch: str) -> int:
    """Index just past the bracket that closes the one at ``start``."""
    depth = 0
    i, n = start, len(source)
    while i < n:
        ch = source[i]
        if ch in "\"'`":
            match = _STRING_LITERAL.match(source, i)
            if match:
                i = match.end()
                continue
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return n


class _TsxScanner:
    def __init__(self, source: str, path: str) -> None:
        self.raw = source
        self.src = _blank_comments(source)
        self.path = path
        self.line_starts = [0] + [m.end() for m in re.finditer(r"\n", source)]
        self.functions = self._function_lines()
        self.found: list[PlayerString] = []

    def _function_lines(self) -> list[tuple[int, str]]:
        found: list[tuple[int, str]] = []
        for number, line in enumerate(self.src.split("\n"), start=1):
            match = _FUNCTION_DECL.match(line)
            if match:
                found.append((number, match.group(1) or match.group(2)))
        return found

    def _line_of(self, offset: int) -> int:
        lo, hi = 0, len(self.line_starts)
        while lo + 1 < hi:
            mid = (lo + hi) // 2
            if self.line_starts[mid] <= offset:
                lo = mid
            else:
                hi = mid
        return lo + 1

    def _function_at(self, line: int) -> str:
        name = "<module>"
        for start, candidate in self.functions:
            if start > line:
                break
            name = candidate
        return name

    def _add(self, start: int, end: int, text: str, kind: str) -> None:
        text = re.sub(r"\s+", " ", text).strip()
        if not is_prose(text) or _CODE_SMELL.search(text):
            return
        line = self._line_of(start)
        self.found.append(
            PlayerString(
                path=self.path,
                line=line,
                end_line=self._line_of(max(start, end - 1)),
                function=self._function_at(line),
                text=text,
                kind=kind,
                placeholders=placeholders_in(text),
            )
        )

    def _add_literal(self, match: re.Match[str], kind: str) -> None:
        body = next(g for g in match.groups() if g is not None)
        text = re.sub(r"\$\{", "{", body) if match.group(3) is not None else body
        self._add(match.start(), match.end(), text, kind)

    def scan(self) -> list[PlayerString]:
        if self.path.endswith(".tsx"):
            self._scan_jsx()
            self._scan_object_text()
        self._scan_toasts()
        unique = {(s.line, s.text): s for s in self.found}
        return sorted(unique.values(), key=lambda s: (s.line, s.text))

    def _scan_object_text(self) -> None:
        """``{ label: 'Who this is' }``: option and menu rows a component renders."""
        for match in _OBJECT_TEXT_KEY.finditer(self.src):
            literal = _STRING_LITERAL.match(self.src, match.end())
            if literal:
                self._add_literal(literal, f"prop:{match.group(1)}")

    def _scan_toasts(self) -> None:
        for match in _TOAST.finditer(self.src):
            end = _matching(self.src, match.end() - 1, "(", ")")
            for literal in _STRING_LITERAL.finditer(self.src, match.end(), end - 1):
                self._add_literal(literal, "toast")

    def _scan_jsx(self) -> None:
        src = self.src
        depth = 0
        i = 0
        while True:
            match = _TAG_OPEN.search(src, i)
            if match is None:
                return
            closing = match.group(1) == "/"
            tag_end, self_closing = self._scan_tag(match.end(), closing)
            if closing:
                depth = max(0, depth - 1)
            elif not self_closing:
                depth += 1
            if depth > 0:
                self._scan_children(tag_end)
            i = tag_end

    def _scan_tag(self, i: int, closing: bool) -> tuple[int, bool]:
        """Read a tag's attributes; return (offset past '>', self-closing)."""
        src, n = self.src, len(self.src)
        while i < n:
            ch = src[i]
            if ch == ">":
                return i + 1, src[i - 1] == "/"
            if ch == "{":
                i = _matching(src, i, "{", "}")
                continue
            prop = None if closing else re.match(r"([A-Za-z][\w-]*)=", src[i:])
            if prop:
                i = self._scan_prop(prop.group(1), i + prop.end())
                continue
            i += 1
        return n, False

    def _scan_prop(self, name: str, value_start: int) -> int:
        """Record a text prop's string value; return the offset past the value."""
        src, n = self.src, len(self.src)
        shown = TSX_TEXT_PROP.match(name) is not None
        if value_start < n and src[value_start] in "\"'":
            literal = _STRING_LITERAL.match(src, value_start)
            if literal is None:
                return value_start
            if shown:
                self._add_literal(literal, f"prop:{name}")
            return literal.end()
        if value_start < n and src[value_start] == "{":
            end = _matching(src, value_start, "{", "}")
            inner = src[value_start + 1 : end - 1]
            offset = value_start + 1 + (len(inner) - len(inner.lstrip()))
            literal = _STRING_LITERAL.match(src, offset)
            whole = literal is not None and literal.end() == end - 1 - (
                len(inner) - len(inner.rstrip())
            )
            if shown and whole and literal is not None:
                self._add_literal(literal, f"prop:{name}")
            return end
        return value_start

    def _scan_children(self, i: int) -> None:
        """Collect the text run after a tag, with simple ``{expr}`` kept as slots."""
        src, n = self.src, len(self.src)
        start = i
        parts: list[str] = []
        while i < n and src[i] != "<":
            if src[i] == "{":
                end = _matching(src, i, "{", "}")
                inner = src[i + 1 : end - 1]
                if "<" in inner:
                    break
                literal = _STRING_LITERAL.fullmatch(inner.strip())
                if literal:
                    parts.append(next(g for g in literal.groups() if g is not None))
                else:
                    for quoted in _STRING_LITERAL.finditer(src, i + 1, end - 1):
                        body = next(g for g in quoted.groups() if g is not None)
                        if " " in body.strip() or body[:1].isupper():
                            self._add_literal(quoted, "jsx")
                    parts.append("{" + inner.strip() + "}")
                i = end
                continue
            parts.append(src[i])
            i += 1
        text = "".join(parts)
        # A run that begins right after an expression closed carries its tail.
        text = re.sub(r"^[\s)}\]]+", "", text)
        if not text.strip() or _CODE_SMELL.search(text):
            return
        literal_words = _PLACEHOLDER.sub("", text)
        if not re.search(r"[A-Za-z]{2}", literal_words):
            return
        if re.search(r"[(){}\[\]]\s*$", literal_words.strip()) and ":" in literal_words:
            return
        self._add(start, i, text, "jsx")


def extract_tsx(source: str, path: str) -> list[PlayerString]:
    """Every player string in a TSX or TS module, in source order."""
    return _TsxScanner(source, path).scan()


def extract(source: str, path: str) -> list[PlayerString]:
    """Player strings in ``source``, or ``[]`` when ``path`` is out of scope."""
    if not is_player_facing_path(path):
        return []
    if path.endswith(".py"):
        return extract_python(source, path)
    return extract_tsx(source, path)
