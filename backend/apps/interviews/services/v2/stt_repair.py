"""Speech-to-text repair for interview answers (rule based, deterministic, no I/O).

``repair(text)`` fixes the mistakes browsers' recognisers make on tech vocabulary
("cooper netties" -> Kubernetes), drops disfluencies, turns spelled-out numbers into digits and
ALWAYS keeps the original string so nothing is lost.  It never adds a word the speaker did not
say, except the canonical spelling of a term the recogniser split or misheard.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# --------------------------------------------------------------------------- #
# tech vocabulary: (regex, canonical).  Longest / most specific first.
# --------------------------------------------------------------------------- #
_TECH: list[tuple[str, str]] = [
    (r"re\s+(?:peat|peet)", "repeat"),
    (r"re\s+phrase", "rephrase"),
    (r"clar\s+if(?:y|ie)", "clarify"),
    (r"postgresql", "PostgreSQL"),
    (r"post\s?gr(?:ess|es|e|ase|ace)s?\s+(?:sequel|sql|s q l|ess queue el)", "PostgreSQL"),
    (r"post\s?gr(?:ess|es|e|ase|ace)(?:\s?(?:sql|s q l))?", "Postgres"),
    (r"my\s+(?:sequel|s q l|ess queue el)", "MySQL"),
    (r"(?:microsoft\s+)?sequel\s+server", "SQL Server"),
    (r"\bno\s+(?:sequel|s q l)\b", "NoSQL"),
    (r"\bsequel\b(?!\s+to\b)", "SQL"),
    (r"ess\s+queue\s+el", "SQL"),
    (r"(?:cooper|cooper's|kuber|cuber|cube er|kubo|coober)\s?(?:net|nett|neti|nete|nat)(?:ies|ees|is|es|ease|ys|iss)",
     "Kubernetes"),
    (r"kubernetis|kubernets|kubernete|kubernetties|kuberneties|kubernates|cuber\s?netes", "Kubernetes"),
    (r"k\s?(?:8|eight|ate)\s?s\b|kay\s+eight\s+ess", "k8s"),
    (r"(?:cube|kube|cubes|coop)\s?(?:cuttle|cuddle|cutle|control|ctl|cattle|kuttle|cuttel)", "kubectl"),
    (r"engine\s?(?:x|ex|ecks)\b", "nginx"),
    (r"terra\s?(?:form|farm)s?", "Terraform"),
    (r"an\s?(?:sibel|sible|sibble|sybil|sable)\b|ansel\s?(?:bull|ble)", "Ansible"),
    (r"prom\s?(?:e|ee|i)?\s?(?:thee|the|th)\s?(?:us|is|ous)\b|prom\s?ethius|pro\s?me\s?theus", "Prometheus"),
    (r"graf\s?(?:an|ahn)\s?(?:a|ah)|gra\s?fana", "Grafana"),
    (r"dock\s?(?:er|her|ur)s?\b", "Docker"),
    (r"(?:cough|cafe|caf)\s?(?:ka|kah)\b|kaf\s?ka", "Kafka"),
    (r"red\s?(?:is|iss)\b(?=\s+(?:cache|cluster|sentinel|queue|server|instance|for|as|to|and))", "Redis"),
    (r"jenkin(?:s)?\b|jen\s?kins", "Jenkins"),
    (r"git\s?hub", "GitHub"),
    (r"git\s?lab", "GitLab"),
    (r"mongo\s?(?:db|d b|dee bee)", "MongoDB"),
    (r"elastic\s?search", "Elasticsearch"),
    (r"cloud\s?watch", "CloudWatch"),
    (r"cloud\s?formation", "CloudFormation"),
    (r"java\s?script", "JavaScript"),
    (r"type\s?script", "TypeScript"),
    (r"pie\s?thon|pyton", "Python"),
    (r"\b(?:ess|s)\s?(?:three|3)\b(?!\s?(?:times|years|months|engineers|services|teams))", "S3"),
    (r"(?:e|easy|ec)\s?(?:two|2|to)\b(?=\s+(?:instance|instances|fleet|cluster|machine|hosts?|and|for|with|nodes?))", "EC2"),
    (r"\be\s?k\s?s\b", "EKS"),
    (r"\ba\s?w\s?s\b|\bay\s+double\s?u\s+ess\b", "AWS"),
    (r"\bg\s?c\s?p\b", "GCP"),
    (r"\bc\.?\s?i\.?\s?(?:/|-|slash|and|\s)?\s?c\.?\s?d\.?\b|\bsee\s+eye\s+see\s+dee\b", "CI/CD"),
    (r"\bay\s?pee\s?eye\b|\ba\s?p\s?i\b", "API"),
    (r"\bess\s+aitch\b|\bs\s?h(?=\s+(?:script|file))", "sh"),
    (r"\bdot\s+(?:ess\s+aitch|s\s?h)\b", ".sh"),
    (r"\bdev\s+ops\b", "DevOps"),
    (r"\bs\s?r\s?e\b|\bsee?\s+are\s+e\b", "SRE"),
    (r"\bmicro\s+services?\b", "microservices"),
    (r"\bopen\s?telemetry\b", "OpenTelemetry"),
    (r"\bd\s?n\s?s\b", "DNS"),
    (r"\bt\s?l\s?s\b", "TLS"),
    (r"\bs\s?s\s?h\b", "SSH"),
    (r"\bv\s?p\s?c\b", "VPC"),
    (r"\bk\s?p\s?i\s?s?\b", "KPI"),
]
_TECH_RE: list[tuple[re.Pattern, str]] = [(re.compile(r"(?<![A-Za-z0-9])(?:" + p + r")(?![A-Za-z0-9])", re.I), c) for p, c in _TECH]

# --------------------------------------------------------------------------- #
# fillers
# --------------------------------------------------------------------------- #
# Pure vocal noise.  "like", "so", "well" are NOT stripped: they are ordinary words too.
_FILLER_RE = re.compile(
    r"(?:(?<=\s)|^)(?:u+m+|u+h+|e+r+m*|a+h+m*|h+m+|m+h*m+|uhm+|umm+|you know(?=[,.]|\s+(?:what|like|i|we|the|it|so))|"
    r"i mean(?=[,]|\s+(?:like|you|we|the|it))|sort of like|kind of like)(?:[,.…]+|(?=\s)|$)\s*",
    re.I,
)
_LIKE_FILLER = re.compile(r"(?:^|(?<=[,.]\s))like,\s+|,\s+like,", re.I)
# Only stutters of function words collapse ("the the cache" -> "the cache"); repeated content words are kept because
# repetition is exactly what keyword-stuffing detection needs to see.
_REPEAT_WORD = re.compile(r"\b(the|a|an|i|we|to|and|it|is|so|that|of|in|on|my|our|but|if)(?:\s+\1\b){1,2}", re.I)

# --------------------------------------------------------------------------- #
# numbers
# --------------------------------------------------------------------------- #
_ONES = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
         "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
         "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fourty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
         "eighty": 80, "ninety": 90}
_NUM_WORDS = set(_ONES) | set(_TENS) | {"hundred", "thousand"}
# "one" is also a pronoun; it only becomes a digit in a multi-word number or before a counted noun.
_ONE_UNITS = frozenset(
    "year years month months week weeks day days hour hours minute minutes second seconds service services engineer "
    "engineers team teams cluster clusters server servers hundred thousand million percent person people".split()
)
_UNITS_AFTER_ZERO = frozenset({"percent", "per"})
_SPLIT_TOK = re.compile(r"[A-Za-z']+|\d+(?:\.\d+)?|[^\sA-Za-z\d]|\s+")


def _parse_number(words: list[str]) -> int | None:
    total, cur = 0, 0
    for w in words:
        if w in _ONES:
            cur += _ONES[w]
        elif w in _TENS:
            cur += _TENS[w]
        elif w == "hundred":
            cur = max(cur, 1) * 100
        elif w == "thousand":
            total += max(cur, 1) * 1000
            cur = 0
        elif w == "and":
            continue
        else:
            return None
    return total + cur


def numbers_to_digits(text: str) -> str:
    """'forty percent' -> '40%', 'five years' -> '5 years', 'two hundred and fifty' -> '250'."""
    toks = _SPLIT_TOK.findall(text)
    out: list[str] = []
    i = 0
    n = len(toks)
    while i < n:
        t = toks[i]
        low = t.lower().replace("-", " ")
        if low in _NUM_WORDS:
            j = i
            words: list[str] = []
            k = i
            # greedy run of number words separated by single spaces / hyphens / "and" between hundred/thousand and ones
            while k < n:
                w = toks[k].lower()
                if w in _NUM_WORDS:
                    words.append(w)
                    k += 1
                    j = k
                elif toks[k].isspace() and k + 1 < n and (toks[k + 1].lower() in _NUM_WORDS or
                                                         (toks[k + 1].lower() == "and" and words and
                                                          words[-1] in ("hundred", "thousand") and k + 3 < n and
                                                          toks[k + 3].lower() in _NUM_WORDS)):
                    if toks[k + 1].lower() == "and":
                        words.append("and")
                        k += 3
                    else:
                        k += 1
                elif toks[k] == "-" and k + 1 < n and toks[k + 1].lower() in _NUM_WORDS:
                    k += 1
                else:
                    break
            # drop a trailing "and" never happens (we only add it with a follower)
            # next word after the run
            nxt = ""
            m = j
            while m < n and toks[m].isspace():
                m += 1
            if m < n:
                nxt = toks[m].lower()
            val = _parse_number([w for w in words])
            single_one = words == ["one"]
            single_zero = words == ["zero"]
            # "twenty one": the tokeniser may have split the run on a hyphen ("twenty-one"): handled above
            convert = val is not None
            if single_one and nxt not in _ONE_UNITS:
                convert = False
            if single_zero and nxt not in _UNITS_AFTER_ZERO:
                convert = False
            # "a hundred" / "a thousand" stay as written ("a" is part of the speaker's phrase)
            if convert and val is not None:
                out.append(str(val))
                i = j
                continue
        out.append(t)
        i += 1
    s = "".join(out)
    s = re.sub(r"(\d)\s*(?:percent|per\s?cent)\b", r"\1%", s, flags=re.I)
    return s


# --------------------------------------------------------------------------- #
# public API
# --------------------------------------------------------------------------- #
@dataclass
class RepairResult:
    original: str
    text: str
    repairs: list[tuple[str, str]] = field(default_factory=list)   # (heard, canonical)
    fillers: int = 0
    numbers_converted: bool = False


def _apply_tech(text: str, repairs: list[tuple[str, str]]) -> str:
    for rx, canon in _TECH_RE:
        def _sub(m: re.Match, canon=canon) -> str:
            heard = m.group(0)
            if heard == canon:
                return heard
            out = canon
            if canon == "Postgres" and re.sub(r"\s", "", heard.lower()).endswith("sql"):
                out = "PostgreSQL"
            if heard.lower() != out.lower():
                repairs.append((heard, out))
            return out
        text = rx.sub(_sub, text)
    return text


def strip_fillers(text: str) -> tuple[str, int]:
    count = 0

    def _count(m: re.Match) -> str:
        nonlocal count
        count += 1
        return " "
    t = _FILLER_RE.sub(_count, " " + text + " ")
    t = _LIKE_FILLER.sub(lambda m: ", " if m.group(0).startswith(",") else "", t)
    t = _REPEAT_WORD.sub(lambda m: m.group(1), t)
    t = re.sub(r"\s+([,.!?;:])", r"\1", t)
    t = re.sub(r"([,.])\s*\1+", r"\1", t)
    t = re.sub(r"\s{2,}", " ", t).strip(" ,")
    return t, count


def repair(text: str | None) -> RepairResult:
    """Normalise one raw transcript.  Deterministic; ``original`` is returned untouched."""
    original = text or ""
    t = re.sub(r"\[(?:inaudible|silence|noise|music|laughter|laughs?|crosstalk|unintelligible|pause|static)[^\]]{0,30}\]|"
                 r"\((?:inaudible|silence|noise|laughs?|crosstalk)\)", " ", original)
    t = re.sub(r"\s+", " ", t).strip()
    repairs: list[tuple[str, str]] = []
    t, fillers = strip_fillers(t)
    t = _apply_tech(t, repairs)
    before = t
    t = numbers_to_digits(t)
    return RepairResult(original=original, text=t, repairs=repairs, fillers=fillers,
                        numbers_converted=(t != before))


def normalise(text: str | None) -> str:
    """Convenience: the repaired text only."""
    return repair(text).text
