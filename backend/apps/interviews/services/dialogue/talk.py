"""Small talk before the first question, and answers to what the candidate asks the interviewer."""

from __future__ import annotations

import re

LINES = {
    "en": {
        "small_talk": ["How are you doing today?", "How has your day been so far?", "Before we begin, how are you today?"],
        "small_good": ["Good to hear.", "That's good to hear.", "Glad to hear that."],
        "small_nervous": ["That's completely normal. There's no rush, and we'll take it one step at a time."],
        "small_back": ["I'm doing well, thank you for asking."],
        "clarify_q": ["Good question. Answer for whichever setup you know best. Here it is again:"],
        "simply": ["Let me put it more simply."],
        "simplify_end": ["Just tell me the first thing you would do, and why."],
        "cq_team": "I'm a practice interviewer, so there is no real team behind this round. In a real interview, ask what a normal week looks like and who you would work with.",
        "cq_next": "Your report opens as soon as we finish, with a score and what to work on. In a real interview, ask when you should expect to hear back.",
        "cq_pay": "I can't discuss pay in a practice round. In a real interview it is usually best raised with the recruiter.",
        "cq_learn": "That's worth asking. In a real interview, ask how new people learn the systems and what the first three months look like.",
        "cq_how_good": "You gave some solid answers. The report shows each one with what it covered.",
        "cq_how_more": "You would do better by naming the exact commands and steps you use. The report shows each answer.",
        "cq_self": "I'm a practice interviewer, a computer program and not a real person.",
        "back_to_q": ["Now, back to my question:", "Coming back to the question:"],
    },
    "hi": {
        "small_talk": ["आज आप कैसे हैं?", "आपका दिन अब तक कैसा रहा?", "शुरू करने से पहले, आप कैसे हैं?"],
        "small_good": ["सुनकर अच्छा लगा।", "बहुत अच्छा।"],
        "small_nervous": ["यह बिल्कुल स्वाभाविक है। कोई जल्दी नहीं है, आराम से एक-एक करके चलेंगे।"],
        "small_back": ["मैं ठीक हूँ, पूछने के लिए धन्यवाद।"],
        "clarify_q": ["अच्छा सवाल है। जिस setup को आप सबसे अच्छे से जानते हैं, उसी के हिसाब से बताइए। सवाल फिर से:"],
        "simply": ["आसान शब्दों में पूछता हूँ।"],
        "simplify_end": ["बस बताइए कि सबसे पहले क्या करेंगे, और क्यों।"],
        "cq_team": "यह practice interview है, इसलिए इसके पीछे कोई असली team नहीं है। असली interview में पूछिए कि एक आम हफ़्ता कैसा होता है और आप किसके साथ काम करेंगे।",
        "cq_next": "interview खत्म होते ही आपकी report खुलेगी, जिसमें score और सुधार की बातें होंगी। असली interview में पूछिए कि जवाब कब तक मिलेगा।",
        "cq_pay": "practice round में salary पर बात नहीं कर सकते। असली interview में यह recruiter से पूछना बेहतर है।",
        "cq_learn": "यह पूछने लायक बात है। असली interview में पूछिए कि नए लोग system कैसे सीखते हैं और पहले तीन महीने कैसे होते हैं।",
        "cq_how_good": "आपके कुछ जवाब अच्छे थे। report में हर जवाब दिखेगा।",
        "cq_how_more": "आप जो commands और steps इस्तेमाल करते हैं उन्हें साफ़ बोलेंगे तो और अच्छा होगा। report में हर जवाब दिखेगा।",
        "cq_self": "मैं practice interview लेने वाला एक computer program हूँ, कोई असली इंसान नहीं।",
        "back_to_q": ["अब मेरे सवाल पर वापस:", "चलिए सवाल पर वापस आते हैं:"],
    },
    "te": {
        "small_talk": ["ఈ రోజు ఎలా ఉన్నారు?", "మీ రోజు ఇప్పటివరకు ఎలా గడిచింది?", "మొదలుపెట్టే ముందు, ఎలా ఉన్నారు?"],
        "small_good": ["వినడానికి సంతోషంగా ఉంది.", "చాలా మంచిది."],
        "small_nervous": ["అది పూర్తిగా సహజం. తొందర లేదు, ఒక్కొక్కటిగా నిదానంగా వెళ్దాం."],
        "small_back": ["నేను బాగున్నాను, అడిగినందుకు ధన్యవాదాలు."],
        "clarify_q": ["మంచి ప్రశ్న. మీకు బాగా తెలిసిన setup ప్రకారం చెప్పండి. ప్రశ్న మళ్ళీ:"],
        "simply": ["సులభంగా అడుగుతాను."],
        "simplify_end": ["ముందుగా ఏం చేస్తారో, ఎందుకో మాత్రం చెప్పండి."],
        "cq_team": "ఇది practice interview కాబట్టి దీని వెనక నిజమైన team లేదు. నిజమైన interview లో, ఒక సాధారణ వారం ఎలా ఉంటుందో, ఎవరితో పని చేస్తారో అడగండి.",
        "cq_next": "interview అయిపోగానే మీ report తెరుచుకుంటుంది, అందులో score మరియు మెరుగుపరచాల్సినవి ఉంటాయి. నిజమైన interview లో, జవాబు ఎప్పుడు వస్తుందో అడగండి.",
        "cq_pay": "practice round లో salary గురించి మాట్లాడలేను. నిజమైన interview లో recruiter ని అడగడం మంచిది.",
        "cq_learn": "అడగదగిన విషయం. నిజమైన interview లో, కొత్తవారు system ఎలా నేర్చుకుంటారో, మొదటి మూడు నెలలు ఎలా ఉంటాయో అడగండి.",
        "cq_how_good": "మీ కొన్ని సమాధానాలు బాగున్నాయి. report లో ప్రతి సమాధానం కనిపిస్తుంది.",
        "cq_how_more": "మీరు వాడే commands, steps స్పష్టంగా చెబితే ఇంకా బాగుంటుంది. report లో ప్రతి సమాధానం కనిపిస్తుంది.",
        "cq_self": "నేను practice interview కోసం ఉన్న ఒక computer program ని, నిజమైన మనిషిని కాదు.",
        "back_to_q": ["ఇక నా ప్రశ్నకి వద్దాం:", "మళ్ళీ ప్రశ్నకి వస్తే:"],
    },
}

_NERVOUS = re.compile(r"nervous|anxious|tense|scared|stressed|not (?:too |so |very )?(?:good|great|well)|घबरा|नर्वस|टेंशन|कंగారు|కంగారు|నర్వస్|టెన్షన్|భయం", re.I)
_ASKS_BACK = re.compile(r"how (?:are|about) you|what about you|and you\s*\??$|आप कैसे|आप बताइए|మీరు ఎలా", re.I)

_TOPICS = (
    ("cq_self", r"who are you|are you (?:a |an )?(?:real|human|ai\b|bot|robot|machine|computer)|your name|"
                r"आप कौन|आपका नाम|असली इंसान|మీరు ఎవరు|మీ పేరు|మనిషా"),
    ("cq_how", r"how (?:did|have) i (?:do|done|perform)|how was (?:my|it)|my performance|मैंने कैसा|मेरा प्रदर्शन|నేను ఎలా చేశ|నా performance"),
    ("cq_pay", r"salary|package|pay\b|ctc|compensation|सैलरी|वेतन|జీతం|salary"),
    ("cq_next", r"next (?:step|round)|when (?:will|do) (?:i|we)|hear (?:back|from)|result|feedback|अगला (?:round|राउंड|step)|रिज़ल्ट|कब पता|తర్వాతి round|ఫలితం|ఎప్పుడు తెలుస్త"),
    ("cq_learn", r"learn|training|grow|career|onboard|mentor|सीख|ट्रेनिंग|నేర్చు|శిక్షణ"),
    ("cq_team", r"team|culture|day to day|typical (?:day|week)|role|project|work(?:ing)? (?:hours|from|on)|stack|company|टीम|कंपनी|काम|టీమ్|కంపెనీ|పని"),
)


def small_talk_reply(answer: str) -> str:
    """Which line answers what they said about their day."""
    if _ASKS_BACK.search(answer):
        return "small_back"
    return "small_nervous" if _NERVOUS.search(answer) else "small_good"


def candidate_question(text: str, average_score: float | None) -> str | None:
    """The key in LINES that answers this question, or None when it is about something else."""
    for key, pattern in _TOPICS:
        if re.search(pattern, text or "", re.I):
            if key == "cq_how":
                return "cq_how_good" if (average_score or 0) >= 60 else "cq_how_more"
            return key
    return None


# --- the written report for Hindi and Telugu rounds --------------------------------------------- #
REPORT = {
    "hi": {
        "passed": "आपने यह round पास कर लिया। औसत अंक {score}।",
        "failed": "इस बार पास करने के अंक ({need}) नहीं आए। आपके अंक {score} रहे। दोबारा करने से पहले हर जवाब में ठोस steps बताने का अभ्यास करें।",
        "terms": "आपने इन विषयों का ज़िक्र किया: {terms}।",
        "full": "आपके {n} जवाब विस्तार से थे।",
        "brief": "{n} जवाब बहुत छोटे थे। हर जवाब में दो-तीन steps और एक example दें।",
        "no_terms": "{n} जवाबों में अपेक्षित technical शब्द सुनाई नहीं दिए। जो tools और commands इस्तेमाल करेंगे, उनके नाम लें।",
        "skipped": "{n} सवालों का जवाब नहीं दिया गया। थोड़ा भी अंदाज़ा हो तो बताएँ कि आप सबसे पहले क्या check करेंगे।",
        "too_few": "केवल {n} जवाबों को अंक मिले; पास होने के लिए कम से कम {need} चाहिए।",
        "practice": "अपने जवाब ज़ोर से बोलकर अभ्यास करें: क्या करेंगे, क्यों करेंगे, और कैसे जाँचेंगे।",
        "note": "अंक जवाब की लंबाई और technical शब्दों पर आधारित हैं, पूरे अर्थ पर नहीं।",
    },
    "te": {
        "passed": "మీరు ఈ round పాస్ అయ్యారు. సగటు మార్కులు {score}.",
        "failed": "ఈసారి పాస్ మార్కులు ({need}) రాలేదు. మీ మార్కులు {score}. మళ్ళీ ప్రయత్నించే ముందు ప్రతి సమాధానంలో స్పష్టమైన steps చెప్పడం సాధన చేయండి.",
        "terms": "మీరు ప్రస్తావించిన విషయాలు: {terms}.",
        "full": "మీ {n} సమాధానాలు వివరంగా ఉన్నాయి.",
        "brief": "{n} సమాధానాలు చాలా చిన్నవి. ప్రతి సమాధానంలో రెండు మూడు steps, ఒక example చెప్పండి.",
        "no_terms": "{n} సమాధానాల్లో ఆశించిన technical పదాలు వినిపించలేదు. మీరు వాడే tools, commands పేర్లు చెప్పండి.",
        "skipped": "{n} ప్రశ్నలకు సమాధానం ఇవ్వలేదు. కొంచెం తెలిసినా, ముందుగా ఏం check చేస్తారో చెప్పండి.",
        "too_few": "{n} సమాధానాలకే మార్కులు వచ్చాయి; పాస్ అవ్వడానికి కనీసం {need} కావాలి.",
        "practice": "సమాధానాలు బయటికి చెప్పి సాధన చేయండి: ఏం చేస్తారు, ఎందుకు, ఎలా సరిచూస్తారు.",
        "note": "మార్కులు సమాధానం పొడవు, technical పదాల ఆధారంగా ఇచ్చాం, పూర్తి అర్థం ఆధారంగా కాదు.",
    },
}


def report_text(lang: str, *, passed: bool, score: float, need: float, rows: list[dict], min_answers: int) -> dict:
    """``{"summary", "strengths", "improvements"}`` in Hindi or Telugu from the scored answers' metadata."""
    t = REPORT[lang]
    terms: list[str] = []
    for row in rows:
        terms += [c for c in row.get("concepts_covered") or [] if c not in terms]
    full = sum(1 for r in rows if r.get("quality") in ("strong", "adequate"))
    brief = sum(1 for r in rows if r.get("quality") == "brief")
    no_terms = sum(1 for r in rows if r.get("quality") not in ("skipped", "brief") and not r.get("concepts_covered"))
    skipped = sum(1 for r in rows if r.get("quality") == "skipped")
    answered = len(rows) - skipped
    strengths = ([t["terms"].format(terms=", ".join(terms[:8]))] if terms else []) + ([t["full"].format(n=full)] if full else [])
    improvements = [t["too_few"].format(n=answered, need=min_answers)] if answered < min_answers else []
    improvements += [t[key].format(n=n) for key, n in (("brief", brief), ("no_terms", no_terms), ("skipped", skipped)) if n]
    improvements.append(t["practice"])
    head = t["passed" if passed else "failed"].format(score=round(score), need=round(need))
    return {"summary": f"{head} {t['note']}", "strengths": strengths, "improvements": improvements}
