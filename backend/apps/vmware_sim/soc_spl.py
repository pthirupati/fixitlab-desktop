"""Reporting commands of the console's SPL subset: stats functions, top, rare, timechart, table and rex.

`soc_engine` parses the pipeline and hands these stages here. Anything not modelled raises `SplError`, which the
console reports as a search syntax error and returns no rows.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone


class SplError(ValueError):
    pass


AGGREGATES = ("count", "dc", "distinct_count", "sum", "avg", "min", "max", "values", "list")
COMMANDS = ("stats", "top", "rare", "timechart", "table", "rex")
_SPANS = {"s": 1, "m": 60, "h": 3600, "d": 86400}
_MAX_PATTERN = 200
_NESTED_REPEAT = re.compile(r"\([^()]*[+*}][^()]*\)\s*[+*{]")


def _word(parser, what: str) -> str:
    token = parser._peek()
    if not token or token[0] not in ("word", "quoted"):
        raise SplError(f"expected {what}")
    return parser._next()[1]


def _kind(parser) -> str:
    token = parser._peek()
    return token[0] if token else ""


def _fields(parser) -> list:
    names = [_word(parser, "a field name")]
    while True:
        if _kind(parser) == "comma":
            parser._next()
            names.append(_word(parser, "a field name"))
        elif _kind(parser) == "word" and parser._peek()[1].upper() != "BY":
            names.append(parser._next()[1])
        else:
            return names


def _aggregations(parser, command: str) -> list:
    out = []
    while True:
        raw = _word(parser, "a statistics function")
        func = raw.lower()
        if func not in AGGREGATES:
            raise SplError(f"The specifier '{raw}' is invalid in {command}. Modelled: {', '.join(AGGREGATES)}")
        field = ""
        if _kind(parser) == "lparen":
            parser._next()
            field = _word(parser, f"a field inside {func}()")
            if _kind(parser) != "rparen":
                raise SplError(f"unbalanced parenthesis after {func}(")
            parser._next()
        if not field and func != "count":
            raise SplError(f"{func} needs a field, for example {func}(user)")
        name = f"{func}({field})" if field else func
        if parser._at_keyword("AS"):
            parser._next()
            name = _word(parser, "a name after 'as'")
        out.append((func, field, name))
        if _kind(parser) == "comma":
            parser._next()
            continue
        if _kind(parser) == "word" and parser._peek()[1].lower() in AGGREGATES:
            continue
        return out


def _by(parser) -> list:
    if not parser._at_keyword("BY"):
        return []
    parser._next()
    return _fields(parser)


def _option(parser, key: str) -> str:
    """`key=value` at the current position, or '' when the next word is not that option."""
    tokens, pos = parser.tokens, parser.pos
    if pos + 2 < len(tokens) and tokens[pos][1].lower() == key and tokens[pos + 1] == ("op", "="):
        parser.pos += 3
        return tokens[pos + 2][1]
    return ""


def parse(name: str, parser) -> dict:
    if name == "stats":
        aggs = _aggregations(parser, "stats")
        return {"name": "stats", "aggs": aggs, "by": _by(parser)}
    if name in ("top", "rare"):
        limit = _option(parser, "limit")
        if not limit and _kind(parser) == "word" and parser._peek()[1].isdigit():
            limit = parser._next()[1]
        if limit and not limit.isdigit():
            raise SplError(f"{name}: limit must be a number")
        field = _word(parser, f"a field after '{name}'")
        return {"name": name, "field": field, "limit": int(limit) if limit else 10, "by": _by(parser)}
    if name == "timechart":
        span = _option(parser, "span") or "1h"
        match = re.fullmatch(r"([1-9][0-9]{0,4})([smhd])", span)
        if not match:
            raise SplError("timechart: span must look like 30s, 5m, 1h or 1d")
        aggs = _aggregations(parser, "timechart")
        by = _by(parser)
        if len(aggs) != 1 or len(by) > 1:
            raise SplError("timechart here takes one function and at most one split-by field")
        return {"name": "timechart", "span": int(match[1]) * _SPANS[match[2]], "aggs": aggs, "by": by}
    if name == "table":
        return {"name": "table", "names": _fields(parser)}
    if name == "rex":
        field = _option(parser, "field") or "message"
        token = parser._peek()
        if not token or token[0] != "quoted":
            raise SplError('rex needs a quoted pattern with a named group, for example rex field=message "from (?<ip>\\S+)"')
        pattern = parser._next()[1]
        if len(pattern) > _MAX_PATTERN or _NESTED_REPEAT.search(pattern):
            raise SplError("rex: pattern is too long or nests one repetition inside another")
        try:
            compiled = re.compile(re.sub(r"\(\?<(?![=!])", "(?P<", pattern))
        except re.error as exc:
            raise SplError(f"Encountered an error while compiling the regex: {exc}") from None
        if not compiled.groupindex:
            raise SplError("rex: the pattern has no named group, so it extracts nothing")
        return {"name": "rex", "field": field, "regex": compiled}
    raise SplError(f"unknown command '{name}'")


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _tidy(value: float):
    return int(value) if value == int(value) else round(value, 6)


def _compute(func: str, field: str, rows: list):
    if not field:
        return len(rows)
    values = [r[field] for r in rows if r.get(field) not in (None, "")]
    if func == "count":
        return len(values)
    if func in ("dc", "distinct_count"):
        return len({str(v) for v in values})
    if func == "values":
        return ", ".join(sorted({str(v) for v in values}))
    if func == "list":
        return ", ".join(str(v) for v in values[:100])
    numbers = [n for n in (_number(v) for v in values) if n is not None]
    if not numbers:
        return ""
    if func == "sum":
        return _tidy(sum(numbers))
    if func == "avg":
        return _tidy(sum(numbers) / len(numbers))
    return _tidy(min(numbers) if func == "min" else max(numbers))


def _group(rows: list, by: list) -> dict:
    """Events lacking a split-by field are left out, as a real search does."""
    groups: dict = {}
    for row in rows:
        if any(row.get(f) in (None, "") for f in by):
            continue
        groups.setdefault(tuple(str(row[f]) for f in by), []).append(row)
    return groups


def apply(command: dict, rows: list) -> list:
    name = command["name"]
    if name == "stats":
        by = command["by"]
        groups = _group(rows, by) if by else {(): rows}
        out = [{**dict(zip(by, key)), **{label: _compute(func, field, members) for func, field, label in command["aggs"]}}
               for key, members in groups.items()]
        # Kept from the first version of this console: the busiest group comes first.
        first = command["aggs"][0][2]
        out.sort(key=lambda r: (-(_number(r[first]) or 0), tuple(str(r.get(f, "")) for f in by)))
        return out
    if name in ("top", "rare"):
        field, by = command["field"], command["by"]
        out = []
        for key, members in sorted(_group(rows, by).items() if by else [((), rows)]):
            counts = _group(members, [field])
            total = sum(len(v) for v in counts.values())
            sign = -1 if name == "top" else 1
            ranked = sorted(counts.items(), key=lambda kv: (sign * len(kv[1]), kv[0]))[: command["limit"] or None]
            out += [{**dict(zip(by, key)), field: value[0], "count": len(found),
                     "percent": f"{100.0 * len(found) / total:.6f}"} for value, found in ranked]
        return out
    if name == "timechart":
        span = command["span"]
        func, field, label = command["aggs"][0]
        by = command["by"][0] if command["by"] else ""
        buckets: dict = {}
        for row in rows:
            try:
                when = datetime.strptime(str(row.get("time", ""))[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            buckets.setdefault(int(when.timestamp()) // span, []).append(row)
        if not buckets:
            return []
        first, last = min(buckets), max(buckets)
        if last - first > 2000:
            raise SplError("timechart: too many buckets for this span, use a larger one")
        series = sorted({str(r[by]) for r in rows if r.get(by) not in (None, "")}) if by else []
        out = []
        for slot in range(first, last + 1):
            members = buckets.get(slot, [])
            when = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=slot * span)
            line = {"_time": when.strftime("%Y-%m-%dT%H:%M:%SZ")}
            if by:
                for value in series:
                    line[value] = _compute(func, field, [r for r in members if str(r.get(by)) == value])
            else:
                line[label] = _compute(func, field, members)
            out.append(line)
        return out
    if name == "table":
        return [{k: row.get(k, "") for k in command["names"]} for row in rows]
    if name == "rex":
        out = []
        for row in rows:
            match = command["regex"].search(str(row.get(command["field"], ""))[:2000])
            out.append({**row, **{k: v for k, v in match.groupdict().items() if v is not None}} if match else row)
        return out
    raise SplError(f"unknown command '{name}'")
