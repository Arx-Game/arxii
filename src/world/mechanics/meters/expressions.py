"""Small arithmetic language for staff formulas. Never compile or evaluate Python code."""

import ast
from collections.abc import Mapping
from functools import lru_cache
import math
import operator

from django.core.exceptions import ValidationError

BINARY = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}
COMPARE = {
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}
FUNCTIONS = {
    "min": min,
    "max": max,
    "abs": abs,
    "round": round,
    "ceil": math.ceil,
    "floor": math.floor,
}
MAX_LENGTH = 512
MAX_NODES = 100
MAX_VALUE = 2**53
type Number = int | float
type Formula = str | Number


@lru_cache(maxsize=512)
def parse(text: str) -> ast.expr:
    if len(text) > MAX_LENGTH:
        msg = "Meter expression too long."
        raise ValidationError(msg)
    try:
        root = ast.parse(text, mode="eval").body
    except (SyntaxError, ValueError) as exc:
        msg = "Invalid meter expression: %(text)s"
        raise ValidationError(msg, params={"text": text}) from exc
    nodes = list(ast.walk(root))
    if len(nodes) > MAX_NODES:
        msg = "Meter expression too complex."
        raise ValidationError(msg)
    for node in nodes:
        _validate(node)
    return root


def _validate(node: ast.AST) -> None:
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS or node.keywords:
            msg = "Unknown meter function."
            raise ValidationError(msg)
        if not node.args or (node.func.id not in {"max", "min"} and len(node.args) != 1):
            msg = "Wrong number of meter arguments."
            raise ValidationError(msg)
    elif isinstance(node, ast.Constant):
        _bounded(node.value)
    elif isinstance(node, ast.Name):
        if node.id.startswith("_"):
            msg = "Invalid meter fact."
            raise ValidationError(msg)
    elif not isinstance(
        node,
        (
            ast.Load,
            ast.BinOp,
            ast.UnaryOp,
            ast.BoolOp,
            ast.Compare,
            ast.And,
            ast.Or,
            ast.Not,
            ast.USub,
            ast.UAdd,
            *BINARY,
            *COMPARE,
        ),
    ):
        msg = "Unsupported meter expression."
        raise ValidationError(msg)


def _bounded(value: Number) -> Number:
    if not isinstance(value, (int, float)) or not -MAX_VALUE <= value <= MAX_VALUE:
        msg = "Expected a finite numeric meter value."
        raise ValidationError(msg)
    return value


def _evaluate(node: ast.expr, facts: Mapping[str, Number]) -> Number:  # noqa: C901, PLR0912 - one arm per permitted syntax node
    def visit(child: ast.expr) -> Number:
        return _bounded(_evaluate(child, facts))

    match node:
        case ast.Name(id=name):
            if name not in facts:
                msg = "Missing meter fact %(name)s."
                raise ValidationError(msg, params={"name": name})
            return facts[name]
        case ast.Constant(value=value):
            return value
        case ast.BinOp(left=left, op=op, right=right):
            return BINARY[type(op)](visit(left), visit(right))
        case ast.UnaryOp(op=op, operand=operand):
            value = visit(operand)
            if isinstance(op, ast.Not):
                return not value
            return -value if isinstance(op, ast.USub) else value
        case ast.BoolOp(op=op, values=values):
            predicate = all if isinstance(op, ast.And) else any
            return predicate(visit(item) for item in values)
        case ast.Compare(left=left, ops=ops, comparators=others):
            prior = visit(left)
            for op, other in zip(ops, others, strict=True):
                current = visit(other)
                if not COMPARE[type(op)](prior, current):
                    return False
                prior = current
            return True
        case ast.Call(func=ast.Name(id=name), args=args):
            values = [visit(arg) for arg in args]
            if name in {"min", "max"}:
                return FUNCTIONS[name](values)
            return FUNCTIONS[name](*values)
        case _:
            msg = "Unsupported meter operation."
            raise ValidationError(msg)


def number(formula: Formula, facts: Mapping[str, Number]) -> Number:
    if not isinstance(formula, str):
        return _bounded(formula)
    try:
        return _bounded(_evaluate(parse(formula), facts))
    except ArithmeticError as exc:
        msg = "Invalid arithmetic in meter rule."
        raise ValidationError(msg) from exc


def formula_value(text: str) -> Formula:
    """Read a stored formula back: a plain number is a number, anything else stays text."""
    for kind in (int, float):
        try:
            value = kind(text)
        except ValueError:
            continue
        if math.isfinite(value):
            return value
    return text
