"""What the candidate means when they are not answering.

A phrase only counts when it is the whole utterance: every clause of it must be a request of this kind
(or a filler such as "sorry"). "I'm not sure, but I would check the logs" and "मैं pod को दोबारा restart करूँगा"
are answers, and treating them as requests lost what the candidate had said.
"""

from __future__ import annotations

import re

_END = r"(?: (?:please|sir|madam|ma am|maam|again|sorry|though|na|जी|सर|प्लीज़|प्लीज|అండి|సార్|ప్లీజ్))*"
_YOU = r"(?:(?:can|could|would|will) (?:you )?(?:please )?|please )?"
_QUESTION = r"(?:that|it|this|the question|your question|the last question|that question|this question)"
_AGAIN = r"(?: (?:again|once more|one more time))?"

_PATTERNS = {
    "repeat": [
        rf"(?:(?:can|could|would|will) you )?(?:please )?repeat(?: {_QUESTION})?{_AGAIN}(?: for me)?",
        rf"{_YOU}say (?:that|it) (?:again|once more|one more time)",
        r"(?:can|could) you (?:please )?come again|come again",
        r"pardon(?: me)?",
        r"(?:(?:can|could) you )?(?:say |ask )?(?:that )?one more time",
        rf"i (?:didn t|did not|couldn t|could not) (?:quite )?(?:catch|hear|get)(?: {_QUESTION}| you| what you said)?(?: properly| clearly)?",
        r"what (?:was|is) (?:that|the question)(?: again)?",
        r"(?:क्या )?(?:आप )?(?:कृपया )?(?:(?:यह|वह|अपना) )?(?:(?:सवाल|प्रश्न) )?(?:एक बार )?(?:फिर से|दोबारा|फिर एक बार)"
        r"(?: (?:सवाल|प्रश्न))?(?: (?:बोल|पूछ|कह|बता|दोहरा)\S*)?(?: (?:सकते|सकती) (?:हैं|है))?(?: क्या)?",
        r"(?:सवाल |प्रश्न )?रिपीट(?: (?:कर|कीजिए|करें|करो)\S*)?(?: (?:सकते|सकती) (?:हैं|है))?",
        r"(?:मुझे )?(?:ठीक से )?(?:सुनाई नहीं दिया|सुन नहीं (?:पाया|पाई))",
        r"(?:ఆ )?(?:ప్రశ్న )?(?:ఇంకోసారి|ఒకసారి )?(?:మళ్ళీ|మళ్లీ|ఇంకోసారి)(?: ఒకసారి)?(?: (?:చెప్ప|అడగ|అనండి)\S*)?(?: (?:గలరా|రా))?",
        r"(?:ప్రశ్న )?రిపీట్(?: చే\S*)?",
        r"(?:నాకు )?(?:సరిగ్గా )?(?:వినపడలేదు|వినిపించలేదు)",
    ],
    "rephrase": [
        rf"{_YOU}(?:rephrase|simplify|clarify|explain)(?: {_QUESTION}| what you mean)?(?: a (?:bit|little))?",
        rf"{_YOU}(?:ask|put|say) (?:that|it|this|the question) (?:in )?(?:another|a different|a simpler) (?:way|words)",
        r"(?:sorry )?(?:what (?:do|did) you mean(?: by (?:that|this))?|what does that mean)",
        rf"i (?:don t|do not|didn t|did not) (?:quite )?(?:understand|follow|get)(?: {_QUESTION}| you| what you mean)?",
        r"i (?:am|m) not sure (?:how to approach (?:it|this|that)|what you mean|i (?:understand|follow)(?: (?:you|that|the question))?)",
        r"(?:in )?simpler(?: words| terms)?",
        r"(?:मुझे )?(?:(?:यह )?(?:सवाल|प्रश्न) )?समझ(?: में)? नहीं(?: (?:आया|पाया|पाई|आ रहा))?(?: है)?",
        r"(?:आपका )?क्या मतलब(?: है)?",
        r"(?:क्या )?(?:आप )?(?:(?:यह )?(?:सवाल|प्रश्न) )?(?:(?:थोड़ा|ज़रा) )?आसान (?:भाषा|शब्दों) में (?:बता|पूछ|समझा)\S*"
        r"(?: (?:सकते|सकती) (?:हैं|है))?(?: क्या)?",
        r"(?:నాకు )?(?:ప్రశ్న )?అర్థం (?:కాలేదు|కాలే|కావడం లేదు)",
        r"(?:మీరు )?(?:అంటే ఏమిటి|అర్థం ఏమిటి)",
        r"(?:ప్రశ్న )?(?:కొంచెం )?సులభంగా (?:అడగ|చెప్ప)\S*(?: గలరా)?",
    ],
    "think": [
        r"(?:please )?(?:let me|i need to|i have to) think(?: (?:about|for|on) (?:it|this|that|a (?:moment|minute|second)|a bit))*",
        r"(?:(?:can you |could you |please )?(?:just )?give me |i need )?(?:just )?(?:a|one) (?:moment|minute|second|sec)(?: to think)?",
        r"hold on(?: (?:a|one) (?:moment|minute|second|sec))?",
        r"(?:i am|i m) (?:still )?thinking(?: about (?:it|that|this))?",
        r"(?:(?:मुझे )?(?:थोड़ा )?सोचने (?:दीजिए|दो|दें)|(?:मैं )?सोच (?:रहा|रही) (?:हूँ|हूं))",
        r"(?:(?:मुझे )?एक (?:मिनट|सेकंड)(?: (?:दीजिए|दो|रुकिए))?|रुकिए)",
        r"(?:ఒక్క|ఒక) (?:నిమిషం|సెకను)(?: (?:ఇవ్వండి|ఆగండి))?",
        r"(?:(?:నన్ను )?(?:కొంచెం )?ఆలోచించనివ్వండి|(?:నేను )?ఆలోచిస్తున్నాను|ఆగండి)",
    ],
    "unsure": [
        r"(?:i )?(?:really |actually )?(?:don t|do not|dont) (?:really )?know(?: (?:that|this|it|the answer|"
        r"(?:much )?about (?:this|that|it)|how to (?:do|answer) (?:that|this|it)))?(?: (?:one|yet))?",
        r"(?:i have )?no idea(?: (?:about|on) (?:this|that|it))?",
        r"(?:(?:i am|i m) )?not (?:really |too |very |so )?sure(?: (?:about|of) (?:this|that|it))?(?: one)?",
        r"i (?:have |ve )?never (?:used|worked(?: with| on)?|done|tried) (?:it|that|this|[\w+-]+)(?: before)?",
        r"(?:(?:can|could) (?:we|you|i) |let s |i (?:will|would like to) |i ll )?(?:please )?(?:skip|pass)"
        r"(?: (?:this|it|that|the question|this one|this question|that one))?",
        r"(?:(?:can|could) we )?(?:(?:go|move) (?:on )?to (?:the )?)?next question|(?:can we )?move on",
        r"(?:मुझे )?(?:(?:यह|इसका जवाब|इसके बारे में) )?(?:नहीं पता|पता नहीं|नहीं मालूम|मालूम नहीं)(?: है)?",
        r"अगला सवाल(?: (?:पूछ|लीजिए)\S*)?|(?:इसे |यह सवाल )?छोड़ (?:दीजिए|दो|देते हैं|दें)",
        r"(?:నాకు )?(?:(?:ఇది|దీని గురించి) )?(?:తెలియదు|తెలీదు)|(?:నాకు )?ఐడియా లేదు",
        r"తర్వాతి ప్రశ్న(?: అడగ\S*)?|(?:దీన్ని |ఈ ప్రశ్న )?వదిలే\S+",
    ],
}
_NO = [
    r"(?:no|nope)(?: (?:thank you|thanks|more questions|questions))?",
    r"(?:nothing|not really|not (?:right )?now|not at the moment)(?: (?:else|more|from me|from my side|for now))?",
    r"(?:that s|that is) (?:all|it)(?: (?:from me|from my side|for now))?",
    r"(?:no )?(?:i am|i m) (?:good|fine|all set|okay)",
    r"no (?:more )?questions?(?: from (?:me|my side))?",
    r"(?:जी )?नहीं(?: (?:धन्यवाद|शुक्रिया))?|बस(?: इतना ही)?|(?:कोई सवाल नहीं|और कुछ नहीं)(?: है)?",
    r"(?:ఇంకా )?(?:ఏమీ )?(?:లేదు|లేవు)(?: (?:అండి|ధన్యవాదాలు))?|వద్దు|అంతే|కాదు",
]
_FILLER = re.compile(
    r"^(?:um+|uh+|hm+|erm|sorry|excuse me|okay|ok|so|well|actually|yes|yeah|sir|madam|please|hey|hi|right|sure|thank you|thanks|"
    r"thank you so much|no|जी|सर|मैडम|अच्छा|माफ़ कीजिए|माफ कीजिए|माफ़ करें|हाँ|धन्यवाद|शुक्रिया|సరే|క్షమించండి|సార్|మేడం|అండి|అవును|ధన్యవాదాలు)(?:\s+|$)")
_COMPILED = {name: [re.compile(rf"(?:{p}){_END}") for p in patterns] for name, patterns in _PATTERNS.items()}
_COMPILED_NO = [re.compile(rf"(?:{p}){_END}") for p in _NO]
ORDER = ("repeat", "rephrase", "think", "unsure")


def clauses(text: str) -> list[str]:
    """Lower-case clauses without punctuation."""
    out = []
    for part in re.split(r"[.?!।,;:…]+|\s[-–—]\s|\s(?=but |और |కానీ )", (text or "").lower()):
        part = re.sub(r"[’'`\"“”\-()]", " ", part)
        part = re.sub(r"\s+", " ", part).strip()
        if part:
            out.append(part)
    return out


def _match(clause: str, patterns: list) -> bool:
    """The clause, with any leading fillers set aside, is one of ``patterns``."""
    while clause:
        if any(p.fullmatch(clause) for p in patterns):
            return True
        rest = _FILLER.sub("", clause, count=1)
        if rest == clause:
            return False
        clause = rest
    return False


def _only_filler(clause: str) -> bool:
    while clause:
        rest = _FILLER.sub("", clause, count=1)
        if rest == clause:
            return False
        clause = rest
    return True


def intent(text: str) -> str:
    """"silent", "repeat", "rephrase", "think", "unsure" or "answer"."""
    if not (text or "").strip():
        return "silent"
    if len(text.split()) > 18:
        return "answer"
    found = set()
    for clause in clauses(text):
        name = next((n for n in ORDER if _match(clause, _COMPILED[n])), None)
        if name:
            found.add(name)
        elif not _only_filler(clause):
            return "answer"
    return next((n for n in ORDER if n in found), "answer")


def is_no(text: str) -> bool:
    """The candidate has nothing to ask."""
    parts = clauses(text)
    if not parts or len((text or "").split()) > 10:
        return False
    matched = [_match(c, _COMPILED_NO) for c in parts]
    return any(matched) and all(m or _only_filler(c) for m, c in zip(matched, parts))
