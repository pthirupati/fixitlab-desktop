"""Integer arithmetic for `(( ... ))` and C-style `for` loops, without eval()."""
from __future__ import annotations

import ast
import operator
import re

_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.FloorDiv: operator.floordiv,
        ast.Mod: operator.mod}
_CMP = {ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge, ast.Eq: operator.eq,
        ast.NotEq: operator.ne}
LIMIT = 10 ** 12


def _value(env: dict, expr: str) -> int:
    def walk(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, int):
            return node.value
        if isinstance(node, ast.Name):
            try:
                return int(env.get(node.id) or 0)
            except ValueError:
                return 0
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.Not)):
            v = walk(node.operand)
            return -v if isinstance(node.op, ast.USub) else int(not v)
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
            v = _BIN[type(node.op)](walk(node.left), walk(node.right))
            if abs(v) > LIMIT:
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
            old = _value(env, m.group(2))
            new = old + (1 if "++" in (m.group(1), m.group(3)) else -1)
            env[m.group(2)] = str(new)
            return new if m.group(1) else old
        m = re.fullmatch(r"([A-Za-z_]\w*)\s*([-+*/%]?)=(?!=)(.*)", expr, re.S)
        if m:
            name, op, rest = m.groups()
            value = _value(env, f"{name} {op} ({rest})" if op else rest)
            env[name] = str(value)
            return value
        return _value(env, expr)
    except (SyntaxError, ValueError, ZeroDivisionError):
        return 0
