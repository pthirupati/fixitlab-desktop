"""Paraphrase-tolerant answer matching (offline, deterministic, no dependencies).

``topic_lexicon.concept_coverage`` recognises a concept only when one of its hand-written
alias *phrases* appears verbatim.  A correct answer worded differently ("bounce the pod",
"delete the pod so the controller recreates it", a typo, non-native word order) was
under-scored.  This module adds the pieces that make matching tolerant, each one cheap and
inspectable:

* ``stem`` / ``canon``  - light suffix stripping plus synonym groups ("bounce"/"recycle" -> restart);
* ``tokens``            - the canonical token list of a text;
* ``alias_match``       - literal phrase, OR every content stem of the alias inside one sentence
                          (any order, with typo tolerance for long words);
* ``coverage``          - per-concept strength with partial credit for a partial match, and a
                          ``soft_rate`` whose denominator is capped (a question rarely needs more
                          than three ideas, and the concept list for a question is imperfect);
* ``specifics``         - lexicon-free technical evidence (flags, paths, identifiers, units,
                          commands, acronyms) used when the concept list knows nothing about the
                          question;
* ``is_command_script`` - a sequence of real command lines (command-only answers are legitimate).

Nothing here decides pass/fail; ``conversation/scorer.py`` combines it with the existing gates.
"""

from __future__ import annotations

import re
from functools import lru_cache

from .v2.stt_repair import numbers_to_digits

# --------------------------------------------------------------------------- #
# stemming + synonyms
# --------------------------------------------------------------------------- #
_VOWEL = re.compile(r"[aeiouy]")
_SPLIT = re.compile(r"[^a-z0-9]+")

_PROTECT = frozenset({"kubectl", "docker", "nginx", "redis", "kubernetes", "postgres", "kafka", "terraform",
                      "ansible", "prometheus", "grafana", "bypass", "process", "access", "address", "class",
                      "status", "https", "dns", "ssh", "tls", "css", "bus", "gas", "alias", "canvas", "cross"})


def stem(word: str) -> str:
    """Very small Porter-style stemmer. Only consistency matters: both sides go through it."""
    w = word
    if len(w) <= 3 or w in _PROTECT or w.isdigit():
        return w
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith("sses"):
        return w[:-2]
    for suf in ("ization", "isation", "ations", "ation", "ments", "ment", "ingly", "ness", "ities", "ity",
                "ings", "ing", "edly", "ed", "ers", "er", "ly", "es", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 3 and _VOWEL.search(w[: -len(suf)]):
            if suf in ("es", "s") and w.endswith(("ss", "us", "is")):
                break
            w = w[: -len(suf)]
            break
    if len(w) > 3 and w[-1] == w[-2] and w[-1] not in "lsz":
        w = w[:-1]
    if len(w) > 3 and w.endswith("e"):
        w = w[:-1]
    return w


# Each group lists WORDS (not stems); every member maps to the first one's stem.
_SYNONYM_GROUPS = (
    ("restart", "bounce", "recycle", "reboot", "relaunch"),
    ("delete", "remove", "drop", "purge", "prune", "wipe", "erase", "discard", "destroy", "clean", "cleanup", "clear"),
    ("check", "inspect", "examine", "review", "investigate", "look", "audit", "study", "analyse", "analyze"),
    ("verify", "confirm", "validate", "ensure", "assert", "prove", "test"),
    ("monitor", "watch", "track", "observe", "tail"),
    ("limit", "cap", "quota", "ceiling", "bound", "threshold", "maximum"),
    ("error", "fail", "failure", "crash", "exception", "fault", "die", "dies", "died", "exits", "exit"),
    ("slow", "latency", "lag", "delay", "sluggish", "stall", "hang", "hung", "freeze", "frozen"),
    ("rollback", "revert", "undo", "backout"),
    ("copy", "replicate", "mirror", "sync", "synchronise", "synchronize"),
    ("increase", "raise", "bump", "grow", "enlarge", "expand", "extend", "upsize"),
    ("decrease", "lower", "reduce", "shrink", "cut", "trim", "downsize"),
    ("find", "locate", "identify", "detect", "discover", "pinpoint", "spot", "diagnose", "determine"),
    ("fix", "resolve", "repair", "remedy", "patch", "correct", "mitigate", "remediate", "cure"),
    ("cause", "reason", "culprit", "origin"),
    ("stop", "halt", "shutdown", "terminate", "kill", "abort", "cancel", "disable"),
    ("start", "launch", "boot", "spawn", "enable", "activate", "initiate"),
    ("create", "make", "provision", "generate", "build", "construct", "produce"),
    ("configure", "tune", "adjust", "tweak", "specify", "define"),
    ("config", "configuration", "settings", "setting", "setup", "parameters", "parameter", "option", "options"),
    ("memory", "ram", "heap"),
    ("log", "logs", "logging", "output", "journal", "journald", "syslog"),
    ("secret", "credential", "password", "passphrase"),
    ("copy", "duplicate", "clone"),
    ("wrong", "incorrect", "mistake", "bug", "defect", "misconfigured", "misconfiguration"),
    ("compare", "diff", "contrast", "versus", "vs"),
    ("run", "execute", "invoke"),
    ("move", "migrate", "transfer", "relocate", "shift"),
    ("schedule", "assign", "allocate"),
    ("update", "upgrade", "patching", "bump"),
    ("replica", "copies"),
    ("connection", "connect", "socket", "session"),
    ("latency", "responsetime", "delay"),
    ("block", "deny", "reject", "refuse", "drop"),
    ("allow", "permit", "whitelist", "allowlist", "grant"),
    ("encrypt", "encrypted", "encryption", "cipher", "scramble"),
    ("isolate", "quarantine", "contain", "segregate"),
    ("scale", "autoscale", "autoscaling", "scaling", "horizontally"),
    ("lock", "mutex", "semaphore", "latch"),
)

SYN: dict[str, str] = {}
for _grp in _SYNONYM_GROUPS:
    _canon = stem(_grp[0])
    for _w in _grp:
        SYN.setdefault(stem(_w), _canon)

_STOP = frozenset(
    "a an the and or but if then than that this these those there here of in on at to for from by with without about "
    "into over under again is are was were be been being have has had having do does did doing i you he she it we they "
    "me him her them my your his its our their what which who whom whose when where why how all any both each few more "
    "most other some such no nor not only own same so too very can will just should now would could may might must "
    "shall as up down out off also then first next finally because really actually basically".split()
)


def canon(word: str) -> str:
    s = stem(word)
    return SYN.get(s, s)


@lru_cache(maxsize=4096)
def _canon_cached(word: str) -> str:
    return canon(word)


# "thirty seconds", "30s" and "30 sec" are one answer, and so are "90%" and "ninety percent".
_UNIT_NAMES = {
    "millisecond": ("ms", "millisecond", "milliseconds"), "second": ("s", "sec", "secs", "second", "seconds"),
    "minute": ("m", "min", "mins", "minute", "minutes"), "hour": ("h", "hr", "hrs", "hour", "hours"), "day": ("d", "day", "days"),
    "kilobyte": ("kb", "kib", "kilobyte", "kilobytes"), "megabyte": ("mb", "mib", "mi", "megabyte", "megabytes"),
    "gigabyte": ("gb", "gib", "gi", "gigabyte", "gigabytes"), "terabyte": ("tb", "tib", "terabyte", "terabytes"),
    "percent": ("%", "percent", "per cent", "pct"),
}
_UNIT_OF = {spelling: name for name, spellings in _UNIT_NAMES.items() for spelling in spellings}
_NUMBER_UNIT = re.compile(
    r"(?<![a-z0-9.])(\d+(?:\.\d+)?)\s*(" + "|".join(sorted(map(re.escape, _UNIT_OF), key=len, reverse=True)) + r")(?![a-z0-9])")


def normalise_numbers(text: str) -> str:
    """Spelled-out numbers become digits and a unit after a number gets one name."""
    t = numbers_to_digits(text or "").lower()
    t = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", t)
    return _NUMBER_UNIT.sub(lambda m: f"{m.group(1)} {_UNIT_OF[m.group(2)]} ", t)


def tokens(text: str, *, keep_stop: bool = False) -> list[str]:
    """Canonical (stemmed, synonym-folded) tokens, stop words removed."""
    out = []
    for raw in _SPLIT.split(normalise_numbers(text)):
        if not raw or (not keep_stop and raw in _STOP):
            continue
        out.append(_canon_cached(raw))
    return out


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?;\n])\s+|\n+", text or "") if s.strip()]


# --------------------------------------------------------------------------- #
# typo tolerance
# --------------------------------------------------------------------------- #
def _within_one(a: str, b: str) -> bool:
    """Damerau-Levenshtein distance <= 1 (insert, delete, substitute, adjacent swap)."""
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la == lb:
        diff = [i for i in range(la) if a[i] != b[i]]
        if len(diff) == 1:
            return True
        return len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]]
    if la > lb:
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    return a[i:] == b[i + 1:]


def _token_present(tok: str, answer_tokens: set[str]) -> bool:
    if tok in answer_tokens:
        return True
    if len(tok) < 6:
        return False
    for cand in answer_tokens:
        if abs(len(cand) - len(tok)) <= 1 and len(cand) >= 5 and cand[0] == tok[0] and _within_one(tok, cand):
            return True
    return False


# --------------------------------------------------------------------------- #
# alias / concept matching
# --------------------------------------------------------------------------- #
_GENERIC_ALIAS_TOKENS = frozenset(
    {"check", "log", "read", "see", "use", "get", "set", "run", "make", "help", "work", "time", "thing", "way", "new",
     "old", "good", "bad", "need", "step", "first", "many", "much", "number", "level", "type", "name", "list", "case",
     "point", "part", "side", "data", "file", "app", "system", "service", "server"}
)


@lru_cache(maxsize=4096)
def _alias_tokens(alias: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(tokens(alias)))


# A command is an answer in its own words: `kubectl delete pod x` ~ "restart the pod", `df -i` ~ "inode usage".
# Each hit adds the plain-English words to the sentence so the concept aliases can match a command-only answer.
COMMAND_EQUIV: tuple[tuple[re.Pattern, str], ...] = tuple(
    (re.compile(rx, re.I), words) for rx, words in (
        (r"kubectl\s+(?:delete\s+pod|rollout\s+restart)", "restart pod recreate"),
        (r"kubectl\s+logs\b.*(?:\s-p\b|--previous)", "previous logs previous container"),
        (r"kubectl\s+logs\b", "container logs"),
        (r"kubectl\s+describe\b", "describe events"),
        (r"kubectl\s+rollout\s+undo", "rollback revert"),
        (r"kubectl\s+rollout\s+status", "verify rollout status"),
        (r"kubectl\s+top\b|docker\s+stats", "resource usage memory cpu"),
        (r"docker\s+(?:system|image|container|volume|builder)\s+prune", "prune cleanup delete unused"),
        (r"docker\s+system\s+df", "disk usage"),
        (r"docker\s+logs", "container logs"),
        (r"docker\s+inspect", "inspect"),
        (r"\bdf\s+-i\b", "inode usage"),
        (r"\bdu\s+-", "disk usage"),
        (r"\blsof\b", "open files deleted file descriptor"),
        (r"\bstrace\b|\bperf\b|\bbpftrace\b", "trace system calls kernel"),
        (r"\biostat\b|\biotop\b|\bvmstat\b", "disk io wait"),
        (r"\bdmesg\b", "kernel log"),
        (r"\bjournalctl\b", "logs"),
        (r"\bsystemctl\s+restart", "restart service"),
        (r"\btcpdump\b|\bwireshark\b|\btshark\b", "packet capture"),
        (r"\btraceroute\b|\btracepath\b|\bmtr\b", "trace path"),
        (r"\bterraform\s+plan\b", "plan preview"),
        (r"\bterraform\s+state\s+mv\b|\bmoved\s*\{", "state move address"),
        (r"\bterraform\s+import\b", "import state"),
        (r"\bexplain(?:\s+analyze)?\b", "query plan"),
        (r"\bcreate\s+(?:unique\s+)?index\b", "index"),
        (r"\bpy-spy\b|\btracemalloc\b|\bobjgraph\b|\bcprofile\b", "profile"),
        (r"\bjmap\b|\bjcmd\b.*heap|\bheapdump\b", "heap dump"),
        (r"\bjstack\b", "thread dump"),
        (r"\bgit\s+revert\b", "revert rollback"),
        (r"\bargon2\b|\bbcrypt\b|\bscrypt\b|\bpbkdf2\b", "password hash salt work factor"),
        (r"\bopenssl\s+s_client\b", "tls handshake certificate"),
        (r"\bnmap\b", "port scan"),
        (r"\bgpresult\b|\bgpupdate\b", "applied policy refresh"),
        (r"\besxcli\b|\besxtop\b", "host performance"),
        (r"\bfor\s+update\b|\bset\s+lock_timeout\b", "lock"),
    )
)


def command_words(sentence: str) -> str:
    """Plain-English equivalents of the commands in a sentence (empty if none)."""
    return " ".join(words for rx, words in COMMAND_EQUIV if rx.search(sentence))


def alias_match(alias: str, sent_tokens: set[str], literal_hit: bool) -> float:
    """1.0 for the literal phrase, 0.8 when all of a multi-word alias' stems occur in the
    sentence, 0.0 otherwise.  Single-word aliases are matched literally or by stem/typo."""
    if literal_hit:
        return 1.0
    toks = _alias_tokens(alias)
    if not toks:
        return 0.0
    if len(toks) == 1:
        t = toks[0]
        if t in _GENERIC_ALIAS_TOKENS and alias.strip().lower() != t:
            return 0.0
        return 0.9 if _token_present(t, sent_tokens) else 0.0
    # every content stem present (any order); a lone generic word must not carry the match
    specific = [t for t in toks if t not in _GENERIC_ALIAS_TOKENS]
    if not specific:
        return 0.0
    if all(_token_present(t, sent_tokens) for t in toks):
        return 0.8
    return 0.0


def coverage(answer: str, signals: list[str], *, listy_fn=None) -> dict:
    """Paraphrase-tolerant replacement for ``topic_lexicon.concept_coverage``.

    Returns the same keys plus ``soft_rate``.  ``covered`` = strength >= 0.6."""
    from apps.interviews.services import topic_lexicon as tl

    if not signals:
        return {"covered": [], "missing": [], "listed_only": [], "rate": 0.0, "weighted_rate": 0.0, "soft_rate": 0.0,
                "strengths": {}}
    sentences = _sentences(answer) or [answer or ""]
    prepared = []
    for sent in sentences:
        low = tl._normalize_for_match(sent)
        toks = tl._tokens(sent)
        fw = sum(1 for t in toks if t in tl._FUNCTION_WORDS)
        ratio = fw / max(len(toks), 1)
        enumerated = bool(tl._LIST_RUN.search(low)) and ratio < 0.22
        bare = len(toks) >= 5 and ratio < 0.12
        listy = (enumerated or bare) and not tl._CMD_LIKE.search(low)
        prepared.append((low, set(tokens(sent + " " + command_words(sent))), listy))
    covered, listed_only, missing = [], [], []
    strengths: dict[str, float] = {}
    for sig in signals:
        aliases = tl._aliases_for(sig)
        res = [(tl._ALIAS_RE_CACHE.get(a) or tl._alias_re(a)) for a in aliases]
        best_clause: dict[int, float] = {}
        best_any: dict[int, float] = {}
        for low, stoks, listy in prepared:
            for i, (a, r) in enumerate(zip(aliases, res)):
                m = alias_match(a, stoks, bool(r.search(low)))
                if m:
                    best_any[i] = max(best_any.get(i, 0), m)
                    if not listy:
                        best_clause[i] = max(best_clause.get(i, 0), m)
        if best_clause:
            need = min(3, max(1, len(res) // 2))
            # evidence mass: literal hits count 1, paraphrase hits 0.8-0.9
            mass = sum(best_clause.values())
            strength = max(0.6, min(1.0, mass / need))
        elif best_any:
            strength = 0.3
        else:
            strength = 0.0
        strengths[sig] = strength
        (covered if strength >= 0.6 else listed_only if strength > 0 else missing).append(sig)
    n = len(signals)
    vals = sorted(strengths.values(), reverse=True)
    m = max(1, min(n, SOFT_NEED))
    soft = sum(vals[:m]) / m
    return {
        "covered": covered,
        "listed_only": listed_only,
        "missing": missing,
        "rate": round((len(covered) + len(listed_only)) / n, 3),
        "weighted_rate": round(sum(vals) / n, 3),
        "soft_rate": round(soft, 3),
        "strengths": strengths,
    }


SOFT_NEED = 3  # a question rarely needs more than three of its (imperfectly chosen) concepts


# --------------------------------------------------------------------------- #
# lexicon-free technical evidence
# --------------------------------------------------------------------------- #
_FLAG = re.compile(r"(?<![\w-])--?[a-zA-Z][\w-]*")
_PATH = re.compile(r"(?<![\w])/[\w.\-]+(?:/[\w.\-]*)+|\b[\w\-]+\.(?:conf|cfg|yaml|yml|json|log|sh|py|tf|xml|ini|sql|toml|service|pem|crt|key|txt|jar)\b")
_DOTTED = re.compile(r"\b[a-z][a-z0-9]*(?:[._][a-z0-9]+)+\b")
_KEBAB = re.compile(r"\b[a-z][a-z0-9]*(?:-[a-z0-9]+)+\b")
_CAMEL = re.compile(r"\b[a-z]+[A-Z][A-Za-z0-9]*\b|\b[A-Z][a-z]+[A-Z][A-Za-z0-9]*\b")
_CAPS = re.compile(r"\b[A-Z][A-Z0-9]{1,}\b")
_NUMUNIT = re.compile(r"\b\d+(?:\.\d+)?\s?(?:%|ms|s|sec|secs|seconds?|minutes?|mins?|hours?|days?|kb|mb|gb|tb|kib|mib|gib|"
                      r"rps|qps|x|k|m)\b|\b\d{2,}\b|\bp9[0-9]\b|\b\d+(?:\.\d+){2,}(?:/\d+)?\b", re.I)
_CALL = re.compile(r"\b[A-Za-z_][\w.]*\([^)]{0,30}\)")
_BACKTICK = re.compile(r"`[^`]+`")
_SEG_SPLIT = re.compile(r"\n+|;|&&|\|\|?")
_CAPS_COMMON = frozenset({"I", "OK", "A", "AM", "PM", "US", "UK", "EU", "OR", "AND", "NOT", "TO", "IF", "SO", "IT", "ID"})


def specifics(text: str, question: str = "") -> set[str]:
    """Lexicon-free technical tokens: flags, paths, identifiers, acronyms, quantities, calls.

    Tokens that also occur in the question are excluded (echoing it is not evidence)."""
    t = text or ""
    found: set[str] = set()
    for rx in (_FLAG, _PATH, _DOTTED, _KEBAB, _CAMEL, _CALL, _BACKTICK):
        for m in rx.findall(t):
            found.add(m.lower().strip("`"))
    for m in _CAPS.findall(t):
        if m not in _CAPS_COMMON:
            found.add(m.lower())
    for m in _NUMUNIT.findall(t):
        found.add(m.lower().strip())
    q = (question or "").lower()
    if q:
        found = {f for f in found if f not in q}
    return found


def is_command_script(text: str) -> bool:
    """Two or more command-looking segments (newline / ; / && / | separated): a command-only answer."""
    segs = [s.strip() for s in _SEG_SPLIT.split(text or "") if s.strip()]
    if len(segs) < 2:
        return False
    cmd = 0
    for s in segs:
        toks = s.split()
        if len(toks) >= 2 and re.match(r"^[\$#>]?\s*[A-Za-z][\w.\-]*$", toks[0]) and not toks[0].lower() in _STOP:
            cmd += 1
    return cmd / len(segs) >= 0.6


# --------------------------------------------------------------------------- #
# sentence-built vs bag of terms (telegraphic answers are fine, bags are not)
# --------------------------------------------------------------------------- #
_VERBISH = frozenset(
    "check run set use enable add create delete remove restart scale rotate revoke reduce increase configure install "
    "deploy apply drain cordon test verify confirm watch monitor compare read look find inspect isolate block allow "
    "move migrate replace rebuild rebase restore backup snapshot patch upgrade update drop kill stop start pin cap "
    "limit tune raise lower split merge truncate vacuum analyze index lock retry throttle cache batch rewrite wrap "
    "return throw catch handle fix resolve revert rollback gate sign scan encrypt hash salt mask expire reset need "
    "needs means mean moves move over causes cause because while when so if then since keep keeps hold holds wait "
    "waits make makes put send sends open close reuse share avoid prevent ensure stay stays take takes give gives get "
    "gets see sees show shows turn use uses used using pull push build builds ship ships call calls spread place "
    "pick choose prefer store stored write writes read reads loop rely depends depend point points tell tells".split()
)
_VERBISH_STEMS = frozenset(stem(v) for v in _VERBISH)


_FLAG_TOKEN = re.compile(r"(?<![\w-])--?[a-zA-Z][\w-]*")
_FW = frozenset(
    "a an the and or but if then than that this these those there here of in on at to for from by with without about "
    "is are was were be been being have has had do does did i you he she it we they my your our their what which who "
    "when where why how because so as not no can will would could should may might must over per plus across during "
    "into onto until while".split()
)


_CORE_FW = frozenset(
    "a an the is are was were be been i you he she it we they my your our their this that these those of to in on at by "
    "from and or but so because if then than as which who not no can will would should must may might".split()
)
BAG_CORE_FW_MAX = 0.08   # articles / pronouns / auxiliaries per word below which (with low glue) a text is a bag
_CODE_PUNCT = re.compile(r"[{}()=>\[\]\"'$|]")
BAG_GLUE_MAX = 0.22      # share of function words + verbs below which a text is a bag of terms
CODE_PUNCT_MIN = 0.12    # structural punctuation per word at/above which a text is code / config / a command


def clause_signals(text: str) -> dict:
    """How sentence-like the text is.

    ``glue`` is the share of function words and verbs among the words (flags and numbers excluded):
    measured on the synthetic corpus, prose and telegraphic answers sit at 0.25-0.70 and bags of
    keywords at 0.0-0.33 (median 0.11).  ``code`` is structural punctuation per word."""
    body = _FLAG_TOKEN.sub(" ", text or "")
    toks = [t for t in _SPLIT.split(body.lower()) if t and not t.isdigit()]
    n = len(toks)
    verbs = sum(1 for t in toks if stem(t) in _VERBISH_STEMS)
    glue = verbs + sum(1 for t in toks if t in _FW and stem(t) not in _VERBISH_STEMS)
    core_fw = sum(1 for t in toks if t in _CORE_FW)
    return {"tokens": n, "verbs": verbs, "glue": glue / n if n else 0.0, "core_fw": core_fw / n if n else 0.0,
            "code": len(_CODE_PUNCT.findall(text or "")) / n if n else 0.0,
            "script": is_command_script(text)}


def is_keyword_bag(text: str, base_dump: bool, stats: dict) -> bool:
    """Keyword-dump test replacing the function-word-ratio rule.

    The old rule (function words < 12% unless the text contains a flag) rejected terse expert
    answers ("Requests drive scheduling; limits are cgroup caps...") and command scripts, and
    waved through command-flavoured bags ("df -i inode IUse ext4 xfs find -delete ...").  A text is
    a bag when it has almost no glue words, is not code / config and is not a command script."""
    c = clause_signals(text)
    if c["tokens"] < 8 or c["script"] or c["code"] >= CODE_PUNCT_MIN:
        return False
    if c["glue"] < BAG_GLUE_MAX or (c["core_fw"] < BAG_CORE_FW_MAX and c["glue"] < 0.35):
        return True
    return c["tokens"] >= 12 and stats.get("unique_ratio", 1.0) < 0.55 and c["glue"] < 0.3


# --------------------------------------------------------------------------- #
# vocabulary the candidate used that is neither everyday English nor in the question
# --------------------------------------------------------------------------- #
@lru_cache(maxsize=1)
def _common_stems() -> frozenset[str]:
    from apps.interviews.services.common_words import COMMON

    return frozenset(stem(w) for w in COMMON) | frozenset(stem(w) for w in _STOP)


@lru_cache(maxsize=1)
def _common_by_letter() -> dict[str, tuple[str, ...]]:
    out: dict[str, list[str]] = {}
    for w in _common_stems():
        if len(w) >= 5:
            out.setdefault(w[0], []).append(w)
    return {k: tuple(v) for k, v in out.items()}


@lru_cache(maxsize=8192)
def _is_common(tok: str) -> bool:
    s = stem(tok)
    if s in _common_stems() or tok in _common_stems():
        return True
    if len(tok) >= 5:  # a typo of an ordinary word is still an ordinary word
        for w in _common_by_letter().get(tok[0], ()):
            if abs(len(w) - len(s)) <= 1 and _within_one(s, w):
                return True
    return False


def rare_terms(text: str, question: str = "") -> set[str]:
    """Distinct stems of words that are not everyday English and not in the question."""
    q = {stem(t) for t in _SPLIT.split((question or "").lower()) if t}
    out = set()
    for tok in _SPLIT.split((text or "").lower()):
        if len(tok) < 4 or tok.isdigit():
            continue
        s = stem(tok)
        if s in q or _is_common(tok):
            continue
        out.add(s)
    return out


_CAUSE = re.compile(r"\b(because|since|so that|which means|therefore|otherwise|due to|as a result|that is why|that's why|"
                    r"this means|means that|leads? to|causes?|caused|why|reason|instead of|rather than|but not)\b", re.I)
_VERIFY = re.compile(r"\b(verify|verif\w*|confirm\w*|check(?:ing)? (?:that|whether|if)|test\w*|monitor\w*|watch\w*|validat\w*|"
                     r"measure\w*|ensure|prove|afterwards?|compare\w*|make sure|double.check|smoke|canary|regression)\b", re.I)
_SEQUENCE = re.compile(r"\b(first|then|next|finally|after|before|once|second|third|step|lastly|later|until|while)\b", re.I)


STRUCTURE_WEIGHTS = {"cause": 0.2, "actions": 0.25, "verify": 0.35, "sequence": 0.2}


def structure_score(text: str) -> float:
    """0..1: the shape of a good answer, cause -> actions -> verification, in order.

    A verification step carries the most weight: it is the cue that separates "do X" from
    "do X and prove it worked" and it is technology independent."""
    c = clause_signals(text)
    w = STRUCTURE_WEIGHTS
    score = w["cause"] if _CAUSE.search(text or "") else 0.0
    score += w["actions"] * (1.0 if c["verbs"] >= 3 else 0.5 if c["verbs"] >= 2 else 0.0)
    score += w["verify"] if _VERIFY.search(text or "") else 0.0
    score += w["sequence"] if _SEQUENCE.search(text or "") else 0.0
    return score


STRUCTURE_FULL_MASS = 4.0  # structure cues count in proportion to the technical content they wrap

EVIDENCE_MASS_FOR_FULL = 9.0
EVIDENCE_MASS_MIN_FULL = 7.5
EVIDENCE_STRUCTURE_SHARE = 0.35
EVIDENCE_FULL_WORDS = 60


def evidence_rate(text: str, question: str = "") -> dict:
    """Lexicon-free 0..1 estimate that the answer says something specific about the question.

    ``mass`` counts distinct specifics (flags, paths, identifiers, acronyms, quantities: 1.0 each)
    and other rare terms (0.6 each); the structure cues add up to a quarter."""
    spec = specifics(text, question)
    rare = rare_terms(text, question)
    spec_stems = {stem(s) for s in spec}
    mass = len(spec_stems) * 1.0 + len(rare - spec_stems) * 0.6
    struct = structure_score(text) * min(1.0, mass / STRUCTURE_FULL_MASS)
    words = len(_SPLIT.split((text or "").strip()))
    # a terse answer has room for fewer ideas: the mass that counts as "full" grows with the length, up to a cap
    full = max(EVIDENCE_MASS_MIN_FULL, min(EVIDENCE_MASS_FOR_FULL, EVIDENCE_MASS_FOR_FULL * words / EVIDENCE_FULL_WORDS))
    rate = (1 - EVIDENCE_STRUCTURE_SHARE) * min(1.0, mass / full) + EVIDENCE_STRUCTURE_SHARE * struct
    return {"rate": round(min(1.0, rate), 3), "mass": round(mass, 1), "structure": round(struct, 2),
            "n_spec": len(spec_stems), "n_rare": len(rare)}


EV_CEIL = 0.95        # evidence alone never counts as more than this much of the expected content
EV_LIFT_COVERED = 0.9  # the lexicon knows the question and the answer matched at least one of its concepts
EV_LIFT_BLIND = 0.5    # the lexicon knows the question and the answer matched none of its concepts
EV_LIFT_UNKNOWN = 0.85   # the lexicon knows nothing about this question: evidence is all there is


def informative_signals(signals: list[str]) -> list[str]:
    """Signals that are topic-specific concepts (not the generic troubleshooting fallbacks)."""
    from apps.interviews.services import topic_lexicon as tl

    out = []
    for sig in signals:
        entry = tl._CONCEPT_BY_NAME.get(sig)
        if entry and entry[0] != "generic":
            out.append(sig)
    return out


def blend_hit_rate(soft: float, ev: float, signals: list[str] | None = None, strengths: dict | None = None) -> float:
    """Concept coverage is the precise signal but only as good as the concept list; evidence
    (specifics + rare terms + structure) is the recall signal for ideas the list does not know.

    When the list DOES know the question and the answer matched none of its concepts, evidence is
    discounted: a fluent answer about something else (or a confident wrong one) is exactly what
    that looks like."""
    target = min(ev, EV_CEIL)
    if target <= soft:
        return soft
    inf = informative_signals(signals or [])
    if not inf:
        lift = EV_LIFT_UNKNOWN
    elif any((strengths or {}).get(s, 0.0) >= 0.6 for s in inf):
        lift = EV_LIFT_COVERED
    else:
        lift = EV_LIFT_BLIND
    return soft + (target - soft) * lift


def strip_question_echo(answer: str, question: str) -> str:
    """Drop sentences that merely restate the question (>= 75% of their content words are the question's)."""
    q = set(tokens(question))
    if not q:
        return answer
    kept = []
    for sent in _sentences(answer):
        st = tokens(sent)
        uniq = list(dict.fromkeys(st))
        if len(uniq) >= 2 and sum(1 for t in uniq if t in q) / len(uniq) >= 0.75:
            continue
        if len(uniq) < 2 and sent.rstrip().endswith("?"):
            continue
        kept.append(sent)
    return "\n".join(kept)
