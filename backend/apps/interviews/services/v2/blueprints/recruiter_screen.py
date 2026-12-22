"""Recruiter screen (HR): current role, motivation, why leaving, notice period, compensation (tactful), work authorisation,
location, culture preferences, availability.  ``coverable`` slots are skipped when memory shows the candidate already covered
the topic (``Memory.topics_covered`` contains the topic key, or a fact of that kind exists)."""

from __future__ import annotations

from ._common import Ctx, entry, make_question

AGENDA = "cover your background, what you're looking for, and a few practical points like timing and logistics"


def _q(slug, text, topic, d, clar, probes=(), signals=None, anti=None):
    return make_question(f"hr.{slug}", text, "hr", topic, d, signals=signals, anti=anti, probes=list(probes), clarifications=clar)


CORE = [
    (_q("current_role", "Walk me through your current role. What do you own, and what does a typical week look like?", "current_role", 1,
        {"scope": "Just the main responsibilities and the kind of work, a couple of minutes is plenty."},
        [("shallow", "What part of that work takes most of your time?"), ("strong", "What have you changed or improved in that role?")],
        ["names responsibilities=own/responsible/team", "gives concrete work=project/system/tool"], ["only job title"]),
     1, 3.0, True),
    (_q("motivation", "What's drawing you to this role in particular?", "motivation", 1,
        {"scope": "Anything that attracted you, the work itself, the team, the growth, or something else."},
        [("shallow", "What would you want to be doing a year from now that you can't do today?"), ("strong", "What would make you decide this was the wrong move?")],
        ["role specific reasons=role/team/work/growth"], ["only mentions pay"]),
     1, 3.0, True),
    (_q("why_leaving", "What's prompting you to look at a change right now?", "why_leaving", 2,
        {"scope": "Only what you're comfortable sharing. It helps me understand what you're hoping to find."},
        [("shallow", "And what would the next role need to have that this one doesn't?")],
        ["constructive framing=growth/learn/looking for"], ["speaks badly of an employer"]),
     2, 2.5, True),
    (_q("notice_period", "What's your notice period, and is there any flexibility on your start date?", "notice_period", 1,
        {"notice": "Whatever your current contract says, including any buyout option if you know of one."},
        [("shallow", "Is there anything that could shorten or lengthen that?")],
        ["states a period=days/weeks/month"], None),
     1, 1.5, True),
    (_q("compensation", "So we can make sure we're aligned, what are your compensation expectations? A rough range is perfectly fine.", "compensation", 2,
        {"compensation": "Base or total package, whichever you think in. A range is fine, and nothing you say here is binding.",
         "range": "Just a ballpark so neither of us wastes time."},
        [("shallow", "Is that base only, or does it include bonus and other components?")],
        ["gives a range or approach=range/around/between/expect"], ["refuses to engage at all"]),
     1, 2.0, True),
    (_q("work_auth", "Do you have the right to work in the country this role is based in, or would you need sponsorship?", "work_auth", 1,
        {"scope": "This is just a standard check we ask everyone."},
        [], ["states status clearly=authorized/visa/citizen/sponsor"], None),
     2, 1.5, True),
    (_q("location", "How do you feel about where this role is based and how often the team works on site?", "location", 1,
        {"scope": "Think about commute, relocation, or remote preferences, whichever applies to you."},
        [("shallow", "Would relocation or travel be something you'd consider?")],
        ["clear preference=remote/hybrid/office/relocate"], None),
     1, 2.0, True),
    (_q("culture", "What kind of team environment do you do your best work in?", "culture", 1,
        {"scope": "Anything that helps, size of team, pace, how decisions get made, how people communicate."},
        [("shallow", "Can you think of a team where that really worked for you?"), ("strong", "And what kind of environment has not worked for you?")],
        ["specific preferences=autonomy/collaborat/pace/feedback"], ["generic buzzwords only"]),
     2, 3.0, True),
    (_q("availability", "Apart from notice, are there any dates or constraints we should know about for interviews or a start?", "availability", 1,
        {"scope": "Holidays, other processes, anything that affects timing."},
        [], None, None),
     2, 1.5, True),
    (_q("search_status", "Are you speaking with other companies at the moment, and roughly where are you in those conversations?", "search_status", 2,
        {"scope": "Only as much as you're comfortable sharing. It helps us move at the right pace."},
        [], None, None),
     3, 1.5, True),
    (_q("role_understanding", "What's your understanding of the role so far, and is there anything you'd like me to clarify?", "role_understanding", 1,
        {"scope": "Just what you've read or heard so far."},
        [("shallow", "Which part of it interests you the most?")],
        ["engages with the role=role/responsib/team"], None),
     3, 2.5, True),
    (_q("strengths", "In a sentence or two, what do you think you'd bring to this role that other candidates might not?", "strengths", 2,
        {"scope": "Think skills, experience, or the way you work."},
        [("shallow", "Can you give me a quick example of that in action?")],
        ["specific strength with evidence=example/built/led/delivered"], ["only adjectives"]),
     3, 2.5, True),
]

WARMUP = [
    make_question("hr.warm.intro", "To start, tell me a little about yourself and what you've been working on recently.", "warmup", "intro", 1,
                  clarifications={"scope": "A short overview is perfect, two or three minutes at most."},
                  probes=[("shallow", "What's the part of that work you enjoy most?")]),
]


def build(ctx: Ctx) -> dict:
    core = [entry(q, tier, est, flex=False, coverable=cov) for q, tier, est, cov in CORE]
    return {"warmup": WARMUP, "core": core}
