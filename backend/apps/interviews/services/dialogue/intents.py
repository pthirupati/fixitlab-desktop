"""What the candidate means when they are not answering.

A phrase only counts when it is the whole utterance: every clause of it must be a request of this kind
(or a filler such as "sorry"). "I'm not sure, but I would check the logs" and "मैं pod को दोबारा restart करूँगा"
are answers, and treating them as requests lost what the candidate had said.
"""

from __future__ import annotations

import re
import unicodedata

_END = r"(?: (?:please|sir|madam|ma am|maam|again|sorry|though|na|जी|सर|ना|प्लीज|कृपया|అండి|సార్|ప్లీజ్))*"
_YOU = r"(?:(?:can|could|would|will) (?:you )?(?:please )?|please )?"
_QUESTION = r"(?:that|it|this|the question|your question|the last question|that question|this question)"
_AGAIN = r"(?: (?:again|once more|one more time))?"

# Hindi: polite words and "the question" around the request, "again", and only request forms of the verb,
# so that "फिर बताऊँगा" (I will tell you later) stays an answer.
_HI_AROUND = (r"(?:(?:क्या|कृपया|प्लीज|ज़रा|आप|मुझे|वो|वह|यह|ये|अपना|अपने|उसे|इसे|सवाल|प्रश्न|क्वेश्चन|question|please|एक बार|को) )*")
_HI_AGAIN = r"(?:फिर से एक बार|एक बार फिर से|एक बार फिर|फिर एक बार|फिर से|दोबारा|दुबारा|एक बार और|एक और बार|वापस|फिर)"
_HI_VERB = (r"(?:बोलिए|बोलिये|बोलें|बोलेंगे|बोलेंगी|बोलो|बोल|पूछिए|पूछिये|पूछें|पूछेंगे|पूछो|पूछ|कहिए|कहिये|कहें|कहो|कह|"
            r"बताइए|बताइये|बताएं|बताएंगे|बताएंगी|बताओ|बता|सुनाइए|सुनाइये|सुनाएं|सुनाओ|सुना|समझाइए|समझाएं)")
_HI_REPEAT = r"(?:दोहराइए|दोहराइये|दोहराएं|दोहराएंगे|दोहराओ|दोहरा|दुहराइए|दुहराएं|दुहरा|रिपीट|repeat)"
_HI_TAIL = (r"(?: (?:कर )?(?:सकते|सकती|सकेंगे|सकेंगी|पाएंगे|पाएंगी)(?: (?:हैं|है))?|"
            r" (?:कर )?(?:दीजिए|दीजिये|दीजिएगा|दें|दो|देंगे|देंगी|कीजिए|कीजिये|करें|करो|करेंगे|करेंगी))?(?: क्या)?")
# Telugu, the same way.
_TE_AROUND = r"(?:(?:దయచేసి|మీరు|ఆ|ఈ|అది|ప్రశ్న|ప్రశ్నను|ప్రశ్నని|question|కొంచెం|నాకు|ఒకసారి) )*"
_TE_AGAIN = r"(?:మళ్ళీ|మళ్లీ|ఇంకోసారి|ఇంకొకసారి|ఇంకో సారి|మరోసారి|మరొకసారి)(?: (?:ఒకసారి|ఇంకోసారి))?"
_TE_VERB = (r"(?:చెప్పండి|చెప్పు|చెప్పగలరా|చెప్పగలుగుతారా|చెబుతారా|చెప్తారా|చెప్పవచ్చా|అడగండి|అడగగలరా|అడుగుతారా|అనండి|"
            r"అంటారా)(?: (?:గలరా|దయచేసి))?")

_PATTERNS = {
    "repeat": [
        rf"(?:(?:can|could|would|will) you )?(?:please )?repeat(?: {_QUESTION})?{_AGAIN}(?: for me)?(?: once more| one more time)?",
        rf"{_YOU}(?:say|ask|read|read out|go over|tell me) (?:(?:{_QUESTION}|me {_QUESTION}) )?(?:again|once more|one more time)(?: for me)?",
        r"(?:can|could|may) i (?:hear|have|get) (?:that|it|the question) (?:again|once more|one more time)",
        r"(?:once more|one more time|again|say again)",
        r"i missed (?:that|it|the question|your question|what you said|the last part)",
        r"(?:i )?(?:can t|cannot|couldn t|could not) hear you(?: properly| clearly)?",
        r"(?:your voice|you) (?:broke|broke up|is breaking|is breaking up|cut out|got cut off|were cut off)",
        r"what (?:did you (?:say|ask)|was your question)(?: again)?",
        r"(?:can|could) you (?:please )?come again|come again",
        r"pardon(?: me)?",
        r"(?:(?:can|could) you )?(?:say |ask )?(?:that )?one more time",
        rf"i (?:didn t|did not|couldn t|could not) (?:quite )?(?:catch|hear|get)(?: {_QUESTION}| you| what you said)?(?: properly| clearly)?",
        r"what (?:was|is) (?:that|the question)(?: again)?",
        # "again", with or without a verb: "फिर से", "एक बार और बताइए", "क्या आप दोबारा बोल सकते हैं"
        rf"{_HI_AROUND}(?!फिर$){_HI_AGAIN}(?: {_HI_AROUND}(?:{_HI_VERB}|{_HI_REPEAT}){_HI_TAIL})?(?: क्या)?",
        rf"{_HI_AROUND}(?:{_HI_AGAIN} )?{_HI_REPEAT}{_HI_TAIL}",   # "दोहरा सकते हैं", "सवाल रिपीट कीजिए"
        r"(?:(?:मुझे|मैं) )?(?:(?:आपकी (?:बात|आवाज)|सवाल|प्रश्न) )?(?:(?:ठीक से|साफ) )?"
        r"(?:सुनाई नहीं (?:दिया|दे रहा|पड़ा)|सुन(?:ाई)? नहीं (?:पाया|पाई|सका|सकी)|आवाज नहीं (?:आई|आ रही))(?: है)?",
        r"(?:(?:आपने|आप) )?क्या (?:कहा|बोला|पूछा|बोले|बोली)(?: आपने)?",
        r"(?:कैन|कुड) यू (?:प्लीज )?रिपीट(?: (?:द )?क्वेश्चन)?(?: (?:अगेन|प्लीज))?|वन्स मोर",
        rf"{_TE_AROUND}{_TE_AGAIN}(?: {_TE_AROUND}{_TE_VERB})?",
        rf"{_TE_AROUND}(?:{_TE_AGAIN} )?(?:రిపీట్|repeat)(?: (?:చేయండి|చెయ్యండి|చేయి|చేస్తారా|చేయగలరా))?",
        r"(?:నాకు )?(?:(?:మీ (?:మాట|గొంతు)|ప్రశ్న) )?(?:(?:సరిగ్గా|సరిగా) )?"
        r"(?:వినపడలేదు|వినబడలేదు|వినిపించలేదు|వినలేదు|వినపడటం లేదు|వినిపించడం లేదు)",
        r"(?:మీరు )?(?:ఏమన్నారు|ఏమి అన్నారు|ఏం అన్నారు|ఏమి అడిగారు|ఏం అడిగారు)",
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
        # "don" alone: recognisers often drop the t of "don't"
        r"(?:i )?(?:really |actually )?(?:don t|don|do not|dont) (?:really )?know(?: (?:that|this|it|the answer|"
        r"(?:much )?about (?:this|that|it)|how to (?:do|answer) (?:that|this|it)))?(?: (?:one|yet))?",
        r"(?:i )?(?:don t|don|do not|dont) know (?:much|anything|a lot)(?: about [\w+-]+)?",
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


def _fold(text: str) -> str:
    """One spelling for what recognisers write several ways: nukta, chandrabindu and zero-width joiners."""
    out = unicodedata.normalize("NFD", text)
    for old, new in (("\u093c", ""), ("\u0901", "\u0902"), ("\u200c", ""), ("\u200d", "")):
        out = out.replace(old, new)
    return unicodedata.normalize("NFC", out)


def _compile(pattern: str) -> re.Pattern:
    return re.compile(_fold(pattern))


_FILLER = _compile(_FILLER.pattern)
_COMPILED = {name: [_compile(rf"(?:{p}){_END}") for p in patterns] for name, patterns in _PATTERNS.items()}
_COMPILED_NO = [_compile(rf"(?:{p}){_END}") for p in _NO]
ORDER = ("repeat", "rephrase", "think", "unsure")

# Questions about the interviewer, the team, the job or how the interview went, not about the question on the table.
_ASKS = [_compile(p) for p in (
    # It has to open like a question, and be about them or the job ("What I would do is ask the team" is neither).
    r"(?:and )?(?!(?:what|how|when|where|why|which) (?:i|we)\b)"
    r"(?=(?:what|which|how|who|where|when|why|do|does|did|is|are|will|can|could|would|may i (?:ask|know)|"
    r"i (?:wanted|want|would like|d like) to (?:ask|know))\b)(?!.*\bin mind\b).*?"
    r"\b(?:your (?:team|company|organi[sz]ation|product|stack|role|name|culture|manager|work)\b|"
    r"(?:do|does|are|did) you(?: guys)?(?: all)? (?:work|use|do|have|follow|run|deploy|offer)\b|you guys\b|"
    r"the (?:team|role|company|position|salary|package|work culture|interview process)\b(?! of\b)|next (?:round|steps?)\b|"
    r"are you (?:a |an )?(?:real|human|ai|bot|robot|machine)\b|who are you\b|"
    r"(?:will|do) i (?:hear|get (?:the )?(?:result|feedback))\b|did i (?:do|perform)\b).*",
    r"(?!.*(?:मैं|हम) )(?=.*(?:क्या|किस|कैसे|कैसा|कौन|कितन|कहां|कब))(?=.*(?:आप(?:की|के|का)? (?:टीम|कंपनी|team|company)|"
    r"आप (?:कौन|असली|इंसान)|आपका नाम|अगला (?:राउंड|round)|सैलरी|वेतन)).*",
    r"(?!.*(?:నేను|మేము) )(?=.*(?:ఏం|ఏమి|ఎలా|ఎవరు|దేని|ఎంత|ఎక్కడ|ఎప్పుడు|పేరు ఏమిటి|మనిషా))"
    r"(?=.*(?:మీ (?:టీమ్|కంపెనీ|team|company|పేరు)|మీరు (?:ఎవరు|నిజమైన|మనిషా)|తర్వాతి (?:రౌండ్|round)|జీతం)).*",
)]


def clauses(text: str) -> list[str]:
    """Lower-case clauses without punctuation."""
    out = []
    # "और" joins clauses, except in "एक बार और" and "एक और बार" (once more).
    for part in re.split(r"[.?!।,;:…]+|\s[-–—]\s|\s(?=but |కానీ )|(?<!एक बार)\s(?=और (?!बार\b))",
                         _fold((text or "").lower())):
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


def asks_interviewer(text: str) -> bool:
    """The whole utterance is a question for the interviewer. An answer that merely mentions a team is not."""
    if len((text or "").split()) > 30:
        return False
    parts = [c for c in clauses(text) if not _only_filler(c)]
    return bool(parts) and all(_match(c, _ASKS) for c in parts)


def is_no(text: str) -> bool:
    """The candidate has nothing to ask."""
    parts = clauses(text)
    if not parts or len((text or "").split()) > 10:
        return False
    matched = [_match(c, _COMPILED_NO) for c in parts]
    return any(matched) and all(m or _only_filler(c) for m, c in zip(matched, parts))
