"""Reject a lookup of a person by name outside the three person services (#5403, ADR-5403-C).

A command that finds another person for itself decides, alone, which face of a masked
character a name reaches, and the copies disagree. Every such lookup goes through one of:

- ``world.scenes.name_search``: someone I can see.
- ``world.scenes.known_faces``: a face I know.
- ``world.scenes.real_person``: who is behind a face.

What is rejected, in a ``filter``, ``exclude``, ``get``, ``Q`` or ``get_object_or_404`` call:

- a ``name`` filter on ``Persona``;
- a filter through a persona relation by its name (``persona__name__iexact``);
- a filter on a character's real name (``character__db_key__iexact``).

A filter that also names one ``character_sheet`` is not rejected: it picks among one
character's own faces.

Suppress with ``# noqa: PERSON_LOOKUP - <reason>`` on a line of the call. The reason is
required.
"""

from __future__ import annotations

import ast
from pathlib import Path
import re
import sys

SERVICE_MODULES = (
    "world/scenes/name_search.py",
    "world/scenes/known_faces.py",
    "world/scenes/real_person.py",
)

_LOOKUPS = {"filter", "exclude", "get", "get_or_create", "Q", "get_object_or_404"}
_OP = (
    r"(__(exact|iexact|plain_iexact|contains|icontains|plain_icontains"
    r"|startswith|istartswith|regex|iregex|in))?$"
)
_FACE_NAME = re.compile(rf"(^|_)personas?__name{_OP}")
_REAL_NAME = re.compile(rf"(^|_)character__db_key{_OP}")
_OWN_NAME = re.compile(rf"^name{_OP}")
_ONE_SHEET = re.compile(r"^character_sheet(_id|__pk)?$")
_SUPPRESSION = re.compile(r"#\s*noqa:\s*PERSON_LOOKUP\b(?P<reason>.*)")


def _call_name(node: ast.Call) -> str:
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return node.func.id if isinstance(node.func, ast.Name) else ""


def _is_about_persona(node: ast.Call) -> bool:
    """Whether the call's receiver chain, or its model argument, is ``Persona``."""
    roots: list[ast.AST] = [node.args[0]] if node.args else []
    receiver: ast.AST = node.func
    while isinstance(receiver, (ast.Attribute, ast.Call)):
        receiver = receiver.value if isinstance(receiver, ast.Attribute) else receiver.func
    roots.append(receiver)
    return any(isinstance(root, ast.Name) and root.id == "Persona" for root in roots)


def _offending_keyword(node: ast.Call) -> str | None:
    names = [keyword.arg for keyword in node.keywords if keyword.arg]
    if any(_ONE_SHEET.match(name) for name in names):
        return None
    persona = _is_about_persona(node)
    for name in names:
        if _FACE_NAME.search(name) or _REAL_NAME.search(name):
            return name
        if persona and _OWN_NAME.match(name):
            return name
    return None


def _suppressed(lines: list[str], node: ast.Call) -> bool:
    for line in lines[node.lineno - 1 : node.end_lineno]:
        match = _SUPPRESSION.search(line)
        if match and match["reason"].strip(" -:()"):
            return True
    return False


def check_source(source: str) -> list[tuple[int, int, str]]:
    """Return ``(line, col, keyword)`` for every unsuppressed person lookup in ``source``."""
    lines = source.splitlines()
    errors = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call) or _call_name(node) not in _LOOKUPS:
            continue
        keyword = _offending_keyword(node)
        if keyword is not None and not _suppressed(lines, node):
            errors.append((node.lineno, node.col_offset, keyword))
    return sorted(errors)


def check_file(path: Path) -> list[tuple[int, int, str]]:
    """Return the lookup errors in the file at ``path``; the services themselves have none."""
    if path.as_posix().endswith(SERVICE_MODULES):
        return []
    try:
        return check_source(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, SyntaxError):
        return []


def main(argv: list[str]) -> int:
    """Lint the given files; print each violation and return 1 if any were found."""
    failed = False
    for filename in argv:
        for lineno, col, keyword in check_file(Path(filename)):
            failed = True
            print(
                f"{filename}:{lineno}:{col + 1}: `{keyword}` finds a person by name outside the "
                "three person services. Use world.scenes.name_search (someone I can see), "
                "world.scenes.known_faces (a face I know) or world.scenes.real_person (who is "
                "behind a face). Suppress with `# noqa: PERSON_LOOKUP - <reason>`."
            )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
