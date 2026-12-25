"""Integer arithmetic for `(( ... ))` and C-style `for` loops, without eval()."""
from __future__ import annotations

import ast
import operator
import re

_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.FloorDiv: operator.floordiv,
        ast.Mod: operator.mod}
_BIN.update({ast.BitAnd: operator.and_, ast.BitOr: operator.or_, ast.BitXor: operator.xor,
             ast.LShift: operator.lshift, ast.RShift: operator.rshift, ast.Pow: operator.pow})
_CMP = {ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge, ast.Eq: operator.eq,
        ast.NotEq: operator.ne}
LIMIT = 2 ** 63          # bash arithmetic is 64-bit


def value_of(env: dict, expr: str) -> int:
    """Value of an expression; raises on bad syntax, division by zero and results past 64 bits."""
    def walk(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, int):
            return node.value
        if isinstance(node, ast.Name):
            try:
                return int(env.get(node.id) or 0)
            except ValueError:
                return 0
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd, ast.Not, ast.Invert)):
            v = walk(node.operand)
            if isinstance(node.op, ast.Not):
                return int(not v)
            return -v if isinstance(node.op, ast.USub) else ~v if isinstance(node.op, ast.Invert) else v
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
            left, right = walk(node.left), walk(node.right)
            # Checked before computing: 9**9**9 would take all the memory there is.
            if isinstance(node.op, (ast.Pow, ast.LShift)) and not 0 <= right <= 63:
                raise ValueError("value too great")
            v = _BIN[type(node.op)](left, right)
            if not isinstance(v, int) or abs(v) > LIMIT:
                raise ValueError("value too great")
            return v
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            return int(_CMP[type(node.ops[0])](walk(node.left), walk(node.comparators[0])))
        if isinstance(node, ast.BoolOp):
            values = [walk(v) for v in node.values]
            return int(all(values) if isinstance(node.op, ast.And) else any(values))
        raise ValueError("syntax error in expression")

    text = expr.replace("$", "").replace("&&", " and ").replace("||", " or ")
    text = re.sub(r"!(?!=)", " not ", text).replace("/", "//")
    return walk(ast.parse(text.strip(), mode="eval").body)


def evaluate(env: dict, expr: str) -> int:
    """Value of one arithmetic expression; assignments (`i++`, `i+=2`, `i=0`) update `env`."""
    expr = expr.strip()
    if not expr:
        return 1
    try:
        m = re.fullmatch(r"(\+\+|--)?\s*([A-Za-z_]\w*)\s*(\+\+|--)?", expr)
        if m and (m.group(1) or m.group(3)):
            old = value_of(env, m.group(2))
            new = old + (1 if "++" in (m.group(1), m.group(3)) else -1)
            env[m.group(2)] = str(new)
            return new if m.group(1) else old
        m = re.fullmatch(r"([A-Za-z_]\w*)\s*([-+*/%]?)=(?!=)(.*)", expr, re.S)
        if m:
            name, op, rest = m.groups()
            value = value_of(env, f"{name} {op} ({rest})" if op else rest)
            env[name] = str(value)
            return value
        return value_of(env, expr)
    except (SyntaxError, ValueError, ZeroDivisionError, RecursionError, MemoryError):
        return 0
