"""Telugu script to the IPA phonemes the Piper Telugu voices were trained on.

Telugu spelling is close to phonetic, so a few rules are enough: each consonant carries an
inherent "a" unless a vowel sign or virama follows, the anusvara sounds as "n", and stress
falls on the first syllable with a lighter one on every other syllable after it.
"""
from __future__ import annotations

import re

_CONSONANTS = dict(zip(
    "కఖగఘఙచఛజఝఞటఠడఢణతథదధనపఫబభమయరఱలళవశషసహ",
    ["k", "kʰ", "ɡ", "ɡʰ", "ŋ", "c", "cʰ", "ɟ", "ɟʰ", "ɲ", "ʈ", "ʈʰ", "ɖ", "ɖʰ", "ɳ", "t", "tʰ", "d", "dʰ", "n",
     "p", "pʰ", "b", "bʰ", "m", "j", "r", "r", "l", "ɭ", "ʋ", "ɕ", "ʂ", "s", "h"]))
_VOWELS = dict(zip("అఆఇఈఉఊఋఎఏఐఒఓఔ",
                   ["a", "aː", "i", "iː", "u", "uː", "ru", "e", "eː", "aɪ", "o", "oː", "aʊ"]))
_SIGNS = dict(zip("ాిీుూృెేైొోౌ", ["aː", "i", "iː", "u", "uː", "ru", "e", "eː", "aɪ", "o", "oː", "aʊ"]))
_VIRAMA = "్"
_PUNCT = set(".,;:!?")


def _word(word: str) -> list[str]:
    parts: list[tuple[str, bool]] = []     # (phoneme, is_vowel)
    i = 0
    while i < len(word):
        ch = word[i]
        if ch in _CONSONANTS:
            parts.append((_CONSONANTS[ch], False))
            nxt = word[i + 1] if i + 1 < len(word) else ""
            if nxt == _VIRAMA:
                i += 2
                continue
            if nxt in _SIGNS:
                parts.append((_SIGNS[nxt], True))
                i += 2
                continue
            parts.append(("a", True))
        elif ch in _VOWELS:
            parts.append((_VOWELS[ch], True))
        elif ch in "ంఁ":
            parts.append(("n", False))
        elif ch == "ః":
            parts.append(("h", False))
        i += 1
    syllables = sum(1 for _p, v in parts if v)
    out: list[str] = []
    n = 0
    for phoneme, vowel in parts:
        if vowel:
            n += 1
            if n == 1:
                out.append("ˈ")
            elif n % 2 == 1 and n < syllables:
                out.append("ˌ")
        out.extend(phoneme)                 # the voice's table is per code point
    return out


def phonemize(text: str) -> list[str]:
    """Code-point phonemes for one sentence; words are separated by spaces, punctuation kept."""
    out: list[str] = []
    for token in re.findall(r"[ఀ-౿‌‍]+|[.,;:!?]", text or ""):
        if token in _PUNCT:
            out.append(token)
            continue
        phonemes = _word(token)
        if phonemes:
            if out:
                out.append(" ")
            out.extend(phonemes)
    return out
