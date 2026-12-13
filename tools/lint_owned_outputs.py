"""Reject a new writer of a game output that already has an owner seam.

A game output is a number the game hands a player or takes from one: Legend, XP,
resonance, money, damage, a condition, a check's outcome. Each one has an owner: one
service function that decides the amount and records it. #4599 found Legend priced in
five places beside its seam, each with its own constant or multiplier, and nothing
had stopped them. The owner's rule (2026-12-11): every award of an output goes
through one shared interface; no system prices it itself.

``tools/owned_outputs.py`` lists every output, its owner, the low-level writers that
only the owner may use, the modules allowed to use them, and a grandfathered
``file: count`` list. This lint parses every production module under ``src/`` and
flags each use of a guarded writer outside the allowed modules:

- a call by name (``create_solo_deed(...)``, ``xp.award_xp(...)``);
- a manager call on a named model (``Wound.objects.create(...)``,
  ``ConditionInstance.objects.filter(...).delete()``);
- an attribute write to a named field (``purse.balance -= n``, ``setattr``, or a
  queryset ``.update(balance=...)`` on the model). Static analysis cannot always tell
  which model ``x.balance`` belongs to, so a write counts when the receiver is typed as
  the model in its function (an annotation, an assignment from ``Model.objects...``,
  a loop over one) or when the receiver's name matches the rule's name pattern;
- ``.delete()`` on a variable typed as a named model;
- a hand-built result object (``CheckResult(...)``);
- a ``random``/``secrets`` call inside a module the registry lists as a check-roll
  site.

The grandfathered count is a ratchet, like ``lint_noqa_ratchet.py``: a file may not
gain a hit, and when a fix lowers its count the baseline must be lowered to match.
Suppress one line with ``# noqa: OWNED_OUTPUT <reason>``; a bare token is still a
finding. Tests, factories and migrations are not scanned.
"""

from __future__ import annotations

import ast
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from owned_outputs import OUTPUTS, OwnedOutput

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC = REPO_ROOT / "src"
SUPPRESSION = re.compile(r"#\s*noqa:.*\bOWNED_OUTPUT\b(?P<reason>.*)$")
_SKIPPED_PATH = re.compile(
    r"(^|/)(tests|migrations|integration_tests)/|(^|/)test_[^/]*\.py$|(^|/)tests\.py$"
    r"|(^|/)factories\.py$|(^|/)test_helpers\.py$"
)


@dataclass(frozen=True)
class Finding:
    """One use of a guarded writer."""

    output: str
    path: str
    line: int
    col: int
    what: str


def _root_name(node: ast.expr) -> str | None:
    """The leftmost bare name of an attribute/call/subscript chain, or None."""
    while True:
        if isinstance(node, ast.Attribute | ast.Subscript):
            node = node.value
        elif isinstance(node, ast.Call):
            node = node.func
        elif isinstance(node, ast.Name):
            return node.id
        else:
            return None


def _tail_name(node: ast.expr) -> str | None:
    """The receiver's own name: ``purse`` for ``purse`` and ``self.purse``."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _annotation_models(annotation: ast.expr | None, models: set[str]) -> set[str]:
    if annotation is None:
        return set()
    text = ast.unparse(annotation)
    return {model for model in models if re.search(rf"\b{model}\b", text)}


def _bind(scope: dict[str, set[str]], target: ast.expr, found: set[str]) -> None:
    if not found:
        return
    if isinstance(target, ast.Name):
        scope.setdefault(target.id, set()).update(found)
    elif isinstance(target, ast.Tuple) and target.elts:
        # `row, _ = Model.objects.get_or_create(...)`: the row is the first element.
        _bind(scope, target.elts[0], found)


_NESTED_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)


def _walk_own_scope(root: ast.AST) -> Iterator[ast.AST]:
    """Every node under ``root`` that is not inside a nested function or class."""
    stack = list(ast.iter_child_nodes(root))
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, _NESTED_SCOPES):
            stack.extend(ast.iter_child_nodes(node))


def _scope_types(func: ast.AST, models: set[str]) -> dict[str, set[str]]:  # noqa: C901
    """Map each local name in ``func`` to the watched models it is known to hold."""
    scope: dict[str, set[str]] = {}
    if isinstance(func, ast.FunctionDef | ast.AsyncFunctionDef):
        arguments = func.args
        for arg in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs):
            found = _annotation_models(arg.annotation, models)
            if found:
                scope.setdefault(arg.arg, set()).update(found)
    for node in _walk_own_scope(func):
        if isinstance(node, ast.AnnAssign):
            _bind(scope, node.target, _annotation_models(node.annotation, models))
        elif isinstance(node, ast.Assign):
            root = _root_name(node.value)
            if root in models:
                for target in node.targets:
                    _bind(scope, target, {root})
        elif isinstance(node, ast.For | ast.AsyncFor | ast.comprehension):
            root = _root_name(node.iter)
            if root in models:
                _bind(scope, node.target, {root})
    return scope


class _Checker(ast.NodeVisitor):
    def __init__(self, output: OwnedOutput, rel: str, source: str) -> None:
        self.output = output
        self.rel = rel
        self.lines = source.splitlines()
        self.findings: list[Finding] = []
        self.models = output.watched_models()
        self.scopes: list[ast.AST] = []
        self.scope_cache: dict[int, dict[str, set[str]]] = {}
        self.random_names: set[str] = set()
        self.random_modules: set[str] = set()
        self.roll_site = output.is_check_roll_site(rel)

    # --- helpers --------------------------------------------------------------------
    def _suppressed(self, node: ast.stmt | ast.expr) -> bool:
        first = node.lineno
        last = node.end_lineno or first
        for lineno in range(first, last + 1):
            if lineno - 1 >= len(self.lines):
                break
            match = SUPPRESSION.search(self.lines[lineno - 1])
            if match and match.group("reason").strip(" -:\t"):
                return True
        return False

    def _hit(self, node: ast.stmt | ast.expr, what: str) -> None:
        if self._suppressed(node):
            return
        self.findings.append(
            Finding(self.output.name, self.rel, node.lineno, node.col_offset, what)
        )

    def _typed_as(self, receiver: ast.expr, models: tuple[str, ...]) -> bool:
        if not isinstance(receiver, ast.Name):
            return False
        for node in reversed(self.scopes):
            scope = self.scope_cache.get(id(node))
            if scope is None:
                scope = self.scope_cache[id(node)] = _scope_types(node, self.models)
            if receiver.id in scope:
                return bool(scope[receiver.id] & set(models))
        return False

    def _field_write(self, receiver: ast.expr, field: str, node: ast.stmt | ast.expr) -> None:
        for rule in self.output.field_writes:
            if field not in rule.fields:
                continue
            name = _tail_name(receiver) or ""
            if self._typed_as(receiver, rule.models) or (
                rule.receiver_names and re.search(rule.receiver_names, name, re.IGNORECASE)
            ):
                self._hit(node, f"writes `{name}.{field}`")
                return

    def _write_targets(self, targets: list[ast.expr], node: ast.stmt | ast.expr) -> None:
        for target in targets:
            if isinstance(target, ast.Tuple | ast.List):
                self._write_targets(list(target.elts), node)
            elif isinstance(target, ast.Attribute):
                self._field_write(target.value, target.attr, node)

    # --- scopes ---------------------------------------------------------------------
    def _visit_scope(self, node: ast.AST) -> None:
        self.scopes.append(node)
        self.generic_visit(node)
        self.scopes.pop()

    def visit_Module(self, node: ast.Module) -> None:
        self._visit_scope(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_scope(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_scope(node)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            if alias.name in ("random", "secrets"):
                self.random_modules.add(alias.asname or alias.name)
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module in ("random", "secrets"):
            self.random_names.update(alias.asname or alias.name for alias in node.names)
        self.generic_visit(node)

    # --- writes ---------------------------------------------------------------------
    def visit_Assign(self, node: ast.Assign) -> None:
        self._write_targets(node.targets, node)
        self.generic_visit(node)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        self._write_targets([node.target], node)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        self._write_targets([node.target], node)
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:  # noqa: C901, PLR0912 - one branch per rule kind
        func = node.func
        name = func.id if isinstance(func, ast.Name) else None
        attr = func.attr if isinstance(func, ast.Attribute) else None
        receiver = func.value if isinstance(func, ast.Attribute) else None
        root = _root_name(receiver) if receiver is not None else None

        for rule in self.output.calls:
            if attr in rule.names or (not rule.attribute_only and name in rule.names):
                self._hit(node, f"calls `{attr or name}`")
                break

        for rule in self.output.managers:
            if attr in rule.methods and root == rule.model:
                self._hit(node, f"calls `{rule.model}.objects...{attr}()`")
                break

        if attr == "delete" and receiver is not None:
            for models in self.output.instance_deletes:
                if self._typed_as(receiver, models):
                    self._hit(node, f"deletes a `{'/'.join(models)}` row")
                    break

        if name in self.output.constructors or attr in self.output.constructors:
            self._hit(node, f"builds a `{name or attr}` by hand")

        if name == "setattr" and len(node.args) >= 2:  # noqa: PLR2004 - (obj, "field", ...)
            field = node.args[1]
            if isinstance(field, ast.Constant) and isinstance(field.value, str):
                self._field_write(node.args[0], field.value, node)

        if attr == "update" and root is not None:
            for rule in self.output.field_writes:
                if root in rule.models and any(kw.arg in rule.fields for kw in node.keywords):
                    self._hit(node, f"updates `{root}` {', '.join(rule.fields)}")
                    break

        if self.roll_site and (
            (root in self.random_modules and receiver is not None)
            or (name is not None and name in self.random_names)
        ):
            self._hit(node, f"rolls `{ast.unparse(func)}` outside the check pipeline")

        self.generic_visit(node)


def check_source(
    source: str, rel: str, outputs: tuple[OwnedOutput, ...] = OUTPUTS
) -> list[Finding]:
    """Every finding in ``source`` (a file at ``rel`` under src/), before allow-lists."""
    relevant = [o for o in outputs if any(word in source for word in o.keywords())]
    if not relevant:
        return []
    tree = ast.parse(source)
    findings: list[Finding] = []
    for output in relevant:
        checker = _Checker(output, rel, source)
        checker.visit(tree)
        findings.extend(checker.findings)
    return findings


def scan(src: Path = SRC, outputs: tuple[OwnedOutput, ...] = OUTPUTS) -> list[Finding]:
    """Every finding in production code under ``src`` that no allow-list covers."""
    findings: list[Finding] = []
    for path in sorted(src.rglob("*.py")):
        rel = path.relative_to(src).as_posix()
        if _SKIPPED_PATH.search(rel):
            continue
        try:
            source = path.read_text(encoding="utf-8")
            found = check_source(source, rel, outputs)
        except (OSError, UnicodeDecodeError, SyntaxError):
            continue
        by_name = {output.name: output for output in outputs}
        findings.extend(f for f in found if not by_name[f.output].is_allowed(f.path))
    return findings


def ratchet_failures(
    findings: list[Finding], outputs: tuple[OwnedOutput, ...] = OUTPUTS
) -> list[str]:
    """Compare per-file counts with each output's grandfathered baseline."""
    failures: list[str] = []
    for output in outputs:
        mine = [f for f in findings if f.output == output.name]
        counts = Counter(f.path for f in mine)
        for path in sorted(set(counts) | set(output.grandfathered)):
            actual = counts.get(path, 0)
            allowed = output.grandfathered.get(path, 0)
            if actual > allowed:
                lines = "\n".join(
                    f"    src/{f.path}:{f.line}:{f.col + 1}: {f.what}"
                    for f in mine
                    if f.path == path
                )
                failures.append(
                    f"{output.name}: src/{path} has {actual} direct write(s) of this output; "
                    f"the baseline allows {allowed}.\n{lines}\n"
                    f"  {output.name} is owned by {', '.join(output.owners)}. Call the owner "
                    "instead of writing or pricing the output here. A new decider of an existing "
                    "output is a defect (#4599). Suppress one line only with "
                    "`# noqa: OWNED_OUTPUT <reason>`."
                )
            elif actual < allowed:
                failures.append(
                    f"{output.name}: src/{path} has {actual} direct write(s), below its "
                    f"grandfathered count of {allowed}. Lock the fix in: set it to {actual} in "
                    "tools/owned_outputs.py (remove the entry at 0)."
                )
    return failures


def registry_failures(src: Path = SRC, outputs: tuple[OwnedOutput, ...] = OUTPUTS) -> list[str]:
    """A registry entry that names a module or owner function that no longer exists."""
    failures: list[str] = []
    for output in outputs:
        for owner in output.owners:
            module, _, func = owner.rpartition(".")
            path = src / (module.replace(".", "/") + ".py")
            if not path.exists() or not re.search(
                rf"^def {re.escape(func)}\b", path.read_text(encoding="utf-8"), re.MULTILINE
            ):
                failures.append(f"{output.name}: owner `{owner}` is not a module-level function.")
        listed = (
            *output.allowed,
            *output.zero_value_tags,
            *output.grandfathered,
            *output.check_roll_sites,
        )
        failures.extend(
            f"{output.name}: `src/{entry}` is listed in the registry but does not exist."
            for entry in listed
            if not (src / entry).exists()
        )
    return failures


def main(argv: list[str]) -> int:
    """Scan src/ (the file arguments pre-commit passes are ignored: counts are per file)."""
    del argv
    failures = registry_failures() + ratchet_failures(scan())
    if failures:
        print("owned-outputs failed:\n\n" + "\n\n".join(failures))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
