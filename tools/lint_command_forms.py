"""Reject a command that does not declare its typed line as ``forms`` (#5350, ADR-5350).

A command is a class in ``src/commands`` that sets a ``key`` (a command set, which builds
itself in ``at_cmdset_creation``, is not one). Every one reads its line through
the one parser: it declares ``forms`` (``commands.syntax.forms.Form``), so the usage line, the
refusals and the numbered list are the same for every command, and no command carries its own
parsing. What is rejected:

- a class with a ``key`` and no ``forms``, in its own body or in a base class written in the
  same file;
- a class whose ``forms`` is an empty tuple or list.

A command that truly cannot fit says so on its class line, with the reason:
``# noqa: COMMAND_FORMS - <reason>``. The reason is required. A command with no acting
character (an account command) or one that is Evennia's own builder grammar is the reason the
council accepted; "no action" alone is not one, because a listing gets a thin listing action.
"""

from __future__ import annotations

import ast
from pathlib import Path
import re
import sys

_SUPPRESSION = re.compile(r"#\s*noqa:\s*COMMAND_FORMS\b(?P<reason>.*)")


def _assigned(node: ast.ClassDef, name: str) -> ast.expr | None:
    """The value a class body assigns to ``name``, or None when it never does."""
    for statement in node.body:
        if isinstance(statement, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name for target in statement.targets
        ):
            return statement.value
        if (
            isinstance(statement, ast.AnnAssign)
            and isinstance(statement.target, ast.Name)
            and statement.target.id == name
            and statement.value is not None
        ):
            return statement.value
    return None


def _is_cmdset(node: ast.ClassDef) -> bool:
    """A command set has a ``key`` too; it is told apart by building itself."""
    return any(
        isinstance(statement, ast.FunctionDef) and statement.name == "at_cmdset_creation"
        for statement in node.body
    )


def _is_empty(value: ast.expr) -> bool:
    return isinstance(value, (ast.Tuple, ast.List)) and not value.elts


def _has_forms(node: ast.ClassDef, classes: dict[str, ast.ClassDef], seen: frozenset[str]) -> bool:
    """Whether the class, or a base written in the same file, declares non-empty ``forms``."""
    declared = _assigned(node, "forms")
    if declared is not None:
        return not _is_empty(declared)
    for base in node.bases:
        name = base.id if isinstance(base, ast.Name) else None
        if (
            name in classes
            and name not in seen
            and _has_forms(classes[name], classes, seen | {name})
        ):
            return True
    return False


def _suppressed(lines: list[str], node: ast.ClassDef) -> bool:
    """Whether the class line (it may span several) carries a noqa with a reason."""
    end = node.body[0].lineno - 1 if node.body else node.lineno
    for line in lines[node.lineno - 1 : max(end, node.lineno)]:
        match = _SUPPRESSION.search(line)
        if match and match["reason"].strip(" -:()"):
            return True
    return False


def check_source(source: str) -> list[tuple[int, int, str]]:
    """Return ``(line, col, class name)`` for every command with no ``forms`` and no reason."""
    lines = source.splitlines()
    tree = ast.parse(source)
    classes = {node.name: node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)}
    errors = []
    for node in classes.values():
        if _assigned(node, "key") is None or _is_cmdset(node):
            continue
        if not _has_forms(node, classes, frozenset({node.name})) and not _suppressed(lines, node):
            errors.append((node.lineno, node.col_offset, node.name))
    return sorted(errors)


def check_file(path: Path) -> list[tuple[int, int, str]]:
    """Return the errors in the file at ``path``; an unreadable file has none."""
    try:
        return check_source(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, SyntaxError):
        return []


def main(argv: list[str]) -> int:
    """Lint the given files; print each violation and return 1 if any were found."""
    failed = False
    for filename in argv:
        for lineno, col, name in check_file(Path(filename)):
            failed = True
            print(
                f"{filename}:{lineno}:{col + 1}: command `{name}` sets a key and declares no "
                "`forms`. A command reads its line through `forms` "
                "(commands.syntax.forms.Form), never its own parser. A command that cannot "
                "fit says why on its class line: `# noqa: COMMAND_FORMS - <reason>`."
            )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
