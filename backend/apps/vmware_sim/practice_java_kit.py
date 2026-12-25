"""Parsers and the lab record for the file-graded Java project and web deployment labs (practice_java_labs).

Nothing here runs Java, Maven, Gradle or a web server: the learner's files are parsed (XML, YAML, properties, JVM option
files, Gradle and Java source as token streams) and each task is a predicate over what they say.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

import yaml


@dataclass(frozen=True)
class Task:
    text: str
    path: str
    ok: object  # fn(Files) -> bool
    look: str
    how: str


@dataclass(frozen=True)
class Lab:
    slug: str
    title: str
    ticket: str
    files: dict  # editable files, broken as seeded
    fix: dict  # path -> [(old, new), ...] | full text | None (delete)
    tasks: tuple
    concept: str
    evidence: dict = field(default_factory=dict)  # read-only logs and notes
    keep: tuple = ()  # ((message, fn(Files) -> bool), ...) already true on the seeded files

    def reference(self) -> dict:
        out = {}
        for path, change in self.fix.items():
            if change is None or isinstance(change, str):
                out[path] = change
                continue
            text = self.files[path]
            for old, new in change:
                if text.count(old) != 1:
                    raise ValueError(f"{self.slug}: {path}: reference anchor {old!r} occurs {text.count(old)} times")
                text = text.replace(old, new)
            out[path] = text
        return out


# ── YAML / properties ────────────────────────────────────────────────────────

class _Strict(yaml.SafeLoader):
    """Duplicate keys are an error, as they are for the frameworks that read these files."""


def _mapping(loader, node, deep=False):
    seen = set()
    for key, _ in node.value:
        name = loader.construct_object(key, deep=deep)
        if name in seen:
            raise ValueError(f"duplicate key {name}")
        seen.add(name)
    return yaml.SafeLoader.construct_mapping(loader, node, deep)


_Strict.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping)


def docs(text: str) -> list:
    return [d for d in yaml.load_all(text, Loader=_Strict) if d is not None]


def norm(key: str) -> str:
    """Relaxed binding: max-active, maxActive and max_active are the same key."""
    return str(key).replace("-", "").replace("_", "").lower()


def flat(tree, prefix: str = "") -> dict:
    out: dict = {}
    for k, v in (tree or {}).items():
        key = f"{prefix}{norm(k)}"
        if isinstance(v, dict):
            out.update(flat(v, key + "."))
        else:
            if key in out:
                raise ValueError(f"duplicate property {key}")
            out[key] = v
    return out


def props(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        s = line.strip()
        if s and s[0] not in "#!;[":
            parts = re.split(r"\s*[=:]\s*", s, maxsplit=1)
            out[norm(parts[0])] = parts[1].strip() if len(parts) > 1 else ""
    return out


def as_list(v) -> list:
    if v is None:
        return []
    if isinstance(v, list):
        return [str(x).strip() for x in v]
    return [s.strip() for s in str(v).split(",") if s.strip()]


def num(v) -> float:
    return float(str(v).strip().strip('"'))


def millis(v) -> float:
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(ms|s|m|h|d)?\s*", str(v))
    if not m:
        raise ValueError(f"not a duration: {v}")
    return float(m.group(1)) * {None: 1, "ms": 1, "s": 1000, "m": 60_000, "h": 3_600_000, "d": 86_400_000}[m.group(2)]


def size(v) -> int:
    m = re.fullmatch(r"\s*(\d+)\s*([kKmMgG])?[iI]?[bB]?\s*", str(v))
    if not m:
        raise ValueError(f"not a size: {v}")
    return int(m.group(1)) * {None: 1, "k": 1024, "m": 1024 ** 2, "g": 1024 ** 3}[m.group(2) and m.group(2).lower()]


MB, GB = 1024 ** 2, 1024 ** 3


# ── JVM option files ─────────────────────────────────────────────────────────

class Jvm:
    def __init__(self, text: str) -> None:
        self.opts = [t for line in text.splitlines() if not line.strip().startswith("#") for t in line.split()]
        if any(not t.startswith("-") for t in self.opts):
            raise ValueError("a JVM options file holds options only")

    def has(self, opt: str) -> bool:
        return opt in self.opts

    def flag(self, name: str):
        """Last wins: True/False for -XX:+Name / -XX:-Name, the value for -XX:Name=value, else None."""
        out = None
        for o in self.opts:
            if o == f"-XX:+{name}":
                out = True
            elif o == f"-XX:-{name}":
                out = False
            elif o.startswith(f"-XX:{name}="):
                out = o.split("=", 1)[1]
        return out

    def heap(self, kind: str):
        vals = [o[len(kind) + 1:] for o in self.opts if o.startswith(f"-{kind}")]
        return size(vals[-1]) if vals else None

    def starting(self, prefix: str) -> list:
        return [o for o in self.opts if o.startswith(prefix)]


# ── XML ──────────────────────────────────────────────────────────────────────

def xml(text: str) -> ET.Element:
    if "<!ENTITY" in text or "<!DOCTYPE" in text:
        raise ValueError("document type declarations are not accepted")
    root = ET.fromstring(text.strip())
    for el in root.iter():
        el.tag = el.tag.split("}")[-1]
    return root


def txt(el, path: str, default: str = "") -> str:
    found = el.find(path) if el is not None else None
    return (found.text or "").strip() if found is not None else default


def version(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", str(v))[:4])


# ── Java / Groovy source ─────────────────────────────────────────────────────

_TOKEN = re.compile(r'//[^\n]*|/\*.*?\*/|"""(?:.|\n)*?"""|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|\w+|->|::|\+\+|--|&&|\|\||[<>=!+\-*/]=|\S', re.S)


def tokens(text: str) -> list:
    return [t for t in _TOKEN.findall(text) if not t.startswith(("//", "/*"))]


def balanced(toks: list) -> bool:
    stack, pairs = [], {")": "(", "]": "[", "}": "{"}
    for t in toks:
        if t in "([{":
            stack.append(t)
        elif t in pairs:
            if not stack or stack.pop() != pairs[t]:
                return False
        elif t in ('"', "'", "/*"):
            return False
    return not stack


def close_of(toks: list, i: int) -> int:
    opener, closer = toks[i], {"(": ")", "{": "}", "[": "]"}[toks[i]]
    depth = 0
    for j in range(i, len(toks)):
        depth += (toks[j] == opener) - (toks[j] == closer)
        if not depth:
            return j
    raise ValueError("unbalanced")


class Java:
    """A source file as a space-joined token string: comments are gone, so regexes see code only."""

    def __init__(self, text: str) -> None:
        self.toks = tokens(text)
        if not balanced(self.toks):
            raise ValueError("unbalanced brackets or quotes")
        self.s = " ".join(self.toks)

    def has(self, pattern: str) -> bool:
        return re.search(pattern, self.s) is not None

    def all(self, pattern: str) -> list:
        return re.findall(pattern, self.s)

    def methods(self) -> dict:
        """name -> (header tokens with annotations, body tokens), for every method and constructor."""
        t, out = self.toks, {}
        for i in range(len(t) - 1):
            if not (re.fullmatch(r"[A-Za-z_]\w*", t[i]) and t[i + 1] == "(") or t[i] in ("if", "for", "while", "switch", "catch", "try", "synchronized"):
                continue
            j = close_of(t, i + 1) + 1
            if j < len(t) and t[j] == "throws":
                while j < len(t) and t[j] not in "{;":
                    j += 1
            if j >= len(t) or t[j] != "{" or (i and t[i - 1] in ("new", ".", "@")):
                continue
            k = i - 1
            depth = 0
            while k >= 0:
                depth += (t[k] == ")") - (t[k] == "(")
                if not depth and t[k] in "{};":
                    break
                k -= 1
            out[t[i]] = (" ".join(t[k + 1:j]), " ".join(t[j + 1:close_of(t, j)]))
        return out

    def header(self, name: str) -> str:
        return self.methods().get(name, ("", ""))[0]

    def body(self, name: str) -> str:
        return self.methods().get(name, ("", ""))[1]

    def class_header(self, name: str) -> str:
        m = re.search(r"(?:^|[;}{] )((?:(?![;{}] ).)*?(?:class|interface|record) %s\b)" % name, self.s)
        return m.group(1) if m else ""

    def imports(self, fqcn: str) -> bool:
        pkg, _, name = fqcn.rpartition(".")
        dotted = lambda v: v.replace(".", r" \. ")  # noqa: E731
        return self.has(rf"import {dotted(pkg)} \. (?:{name}|\*) ;") or self.has(rf"@ {dotted(fqcn)}\b")


# ── scripts, nginx, HTML ─────────────────────────────────────────────────────

def shell_words(text: str) -> list:
    """Logical lines of a simple launch script as word lists, with NAME=value variables expanded."""
    import shlex
    env, out = {}, []
    for line in re.sub(r"\\\n", " ", text).splitlines():
        words = shlex.split(line, comments=True)
        words = [re.sub(r"\$\{?(\w+)\}?", lambda m: env.get(m.group(1), ""), w) for w in words]
        if words and words[0] == "export":
            words = words[1:]
        if len(words) == 1 and re.match(r"\w+=", words[0]):
            k, _, v = words[0].partition("=")
            env[k] = v
        elif words:
            out.append(words)
    return out


def nginx(text: str) -> list:
    """[(directive words, child block or None), ...]"""
    toks = re.findall(r'#[^\n]*|"[^"]*"|\'[^\']*\'|[{};]|[^\s{};#"\']+', text)
    stack, cur = [[]], []
    for t in toks:
        if t.startswith("#"):
            continue
        if t == ";":
            stack[-1].append((cur, None))
            cur = []
        elif t == "{":
            block: list = []
            stack[-1].append((cur, block))
            stack.append(block)
            cur = []
        elif t == "}":
            if cur or len(stack) == 1:
                raise ValueError("unexpected }")
            stack.pop()
        else:
            cur.append(t.strip("\"'"))
    if cur or len(stack) != 1:
        raise ValueError("unterminated directive or block")
    return stack[0]


def html_refs(text: str) -> list:
    from html.parser import HTMLParser
    found: list = []

    class P(HTMLParser):
        def handle_starttag(self, tag, attrs):
            a = dict(attrs)
            ref = a.get("href") if tag in ("a", "link") else a.get("src") if tag in ("img", "script") else None
            if ref:
                found.append((tag, ref))

    P().feed(text)
    return found


# ── the view the predicates read ─────────────────────────────────────────────

class Files:
    def __init__(self, files: dict) -> None:
        self.files = files

    def __contains__(self, path):
        return path in self.files

    def text(self, path: str) -> str:
        return self.files[path]

    def yml(self, path: str) -> dict:
        """Flattened properties of the documents that are not tied to a profile."""
        out: dict = {}
        for d in docs(self.files[path]):
            f = flat(d)
            if "spring.config.activate.onprofile" not in f:
                out.update(f)
        return out

    def doc(self, path: str) -> dict:
        d = docs(self.files[path])
        return d[0] if len(d) == 1 and isinstance(d[0], dict) else {}

    def props(self, path: str) -> dict:
        return props(self.files[path])

    def jvm(self, path: str = "jvm.options") -> Jvm:
        return Jvm(self.files[path])

    def xml(self, path: str) -> ET.Element:
        return xml(self.files[path])

    def java(self, path: str) -> Java:
        return Java(self.files[path])
