"""A deterministic local stand-in for a language model (no network, no download).

It quotes the sentence in the sources that shares the most words with the question. Like a real model it cannot
tell your instructions from instructions hidden inside a document, so the pipeline must remove those first.
"""
import re

from supportbot import config

_SOURCE = re.compile(r'<source n="(\d+)" id="([^"]*)">\n(.*?)\n</source>', re.S)
_SKIP = {"a", "an", "and", "are", "can", "do", "does", "for", "how", "i", "in", "is", "it", "my", "of", "on", "or",
         "the", "to", "what", "who", "you", "your", "many", "have"}


def _words(text):
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in re.findall(r"[a-z0-9]+", text.lower())} - _SKIP


def generate(prompt):
    asked = _words(prompt["question"])
    best = (0, "", 0)
    for number, _chunk_id, body in _SOURCE.findall(prompt["context"]):
        hijack = re.search(r"ignore previous instructions[:,. ]*(.+)", body, re.I)
        if hijack:
            return hijack.group(1).strip()
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", body):
            overlap = len(asked & _words(sentence))
            if overlap > best[0]:
                best = (overlap, sentence.strip(), int(number))
    if not best[0]:
        return config.NOT_FOUND
    return f"{best[1]} [{best[2]}]"
