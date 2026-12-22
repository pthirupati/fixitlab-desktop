# Hiring manager round, candidate: repeat interrupt

*Asks the interviewer to repeat questions and asks process questions.*

Interviewer engine v2, simulated candidate, 30 minute plan, seed 1. 26 interviewer turns, finished at 28% of the scheduled time. Notes in small italics are for reviewers (what the engine decided, and what it understood); the candidate never sees them.

### Stage: opening

**Interviewer:** Hello, and welcome. I'm Priya, Engineering Manager at FixitLab. How's your day going so far?

<sub>*move `ask` - opening / first question*</sub>

**Candidate** (greeting): I'm doing well, thanks for having me today.

**Interviewer:** We have about 30 minutes. I'd like to talk about how you work, one or two projects you've owned, and what you'd want from a team, then leave time for your questions. Does that work?

<sub>*move `ask` - greeting accepted: next opening question*</sub>

**Candidate** (greeting): Yes, that works for me, thank you.

### Stage: warmup

**Interviewer:** To start, tell me about your current team and what you spend most of your time on.

<sub>*move `ask` - greeting accepted: next opening question*</sub>

**Candidate** (strong): I work in a team of eight on the payments platform, where I spend most of my time on the Kubernetes deployment tooling, code reviews and being the second on-call.

<sub>*heard: Works in a team of 8 on the payments platform*</sub>

### Stage: core

**Interviewer:** Good to know about Kubernetes. Tell me about a system or area you owned end to end. How did you decide what was worth your attention?

<sub>*move `acknowledge_and_advance`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (meta): How long is this interview going to take?

**Interviewer:** Let me tell you. We have about 30 minutes in total, and I'll keep an eye on the clock. Okay, back on track. How did you decide what was worth your attention?

<sub>*move `answer_candidate_question`, tone `neutral` - meta question answered generically*</sub>

**Candidate** (strong): I owned our deployment pipeline end to end, deciding priorities by what slowed the most developers and what risked production most.

<sub>*heard: Owned their deployment pipeline end to end, deciding priorities by what slowed the most developers and what risked production most*</sub>

**Interviewer:** That's clear. How did you hand it over, or would you?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (strong): I trained two teammates to take it over.

<sub>*heard: Trained 2 teammates to take it over*</sub>

**Interviewer:** That's helpful, thank you. Earlier you said you owned our deployment pipeline end to end. Walk me through what your own part in it was.

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (repeat): Sorry, can you repeat that?

**Interviewer:** Of course, put briefly. Walk me through what your own part in it was?

<sub>*move `repeat` - repeat_request #1: shorter rephrase*</sub>

**Candidate** (strong): I'm proudest of migrating forty services from VMs to Kubernetes, where I designed the deployment templates and led a team of four, cutting deploy time by sixty percent.

<sub>*heard: Proudest of migrating 40 services from VMs to Kubernetes*</sub>

**Interviewer:** Thanks, so you designed the deployment templates and led a team. You have more important work than your team can deliver this quarter. How do you decide what gets done and what doesn't?

<sub>*move `acknowledge_and_advance`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (strong): I rank work by customer impact, risk and cost against our capacity, agree the criteria with stakeholders, and tell the owners of the dropped items why and when we might revisit.

<sub>*heard: Rank work by customer impact, risk and cost against their capacity, agree the criteria with stakeholders*</sub>

**Interviewer:** Okay, thanks. How do you tell the people whose work gets dropped?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (strong): I tell them directly with the reasoning and offer a date to review.

<sub>*heard: Tell them directly with the reasoning and offer a date to review*</sub>

**Interviewer:** You said cutting deploy time by 60%. Tell me about a time you managed competing demands from several stakeholders. How did you keep everyone aligned?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): I align stakeholders by writing down each group's needs, finding the overlap, negotiating a compromise on scope, and keeping a regular update going so no one is surprised.

<sub>*heard: Align stakeholders by writing down each group's needs, finding the overlap, negotiating a compromise on scope*</sub>

**Interviewer:** Okay, fine. Who ended up unhappy, and how did you handle that?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (strong): One team had to wait a quarter, and I explained why and gave them an interim workaround.

<sub>*heard: 1 team had to wait a quarter; Explained why and gave them an interim workaround*</sub>

**Interviewer:** I picked up on 1 team had to wait a quarter. Tell me about a technical decision you owned. What options did you weigh, and why did you choose the one you did?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (meta): Is there a coding part in this round?

**Interviewer:** Sure, happy to answer. You can ask me to repeat or clarify anything, that's perfectly normal. Returning to what I asked. What options did you weigh, and why did you choose the one you did?

<sub>*move `answer_candidate_question`, tone `neutral` - meta question answered generically*</sub>

**Candidate** (strong): We had to decide whether to rebuild our job scheduler or adopt an open source one, with limited data and a launch coming. As the technical owner I had to make the call and own the result. I listed the options, ran a two-day spike on each, wrote the risks and a reversal plan, consulted the on-call team, and chose the open source scheduler with a thin wrapper. We launched on time, and a year later the wrapper made a switch easy when we outgrew it.

<sub>*heard: Listed the options, ran a 2-day spike on each, wrote the risks and a reversal plan, consulted the on-call team*</sub>

**Interviewer:** Okay, that's very clear. Did the decision hold up, and what would you change?

<sub>*move `probe`, tone `positive` - strong answer: escalate*</sub>

**Candidate** (strong): I make reversible decisions quickly and irreversible ones slowly.

<sub>*heard: Make reversible decisions quickly and irreversible ones slowly*</sub>

**Interviewer:** It was useful to hear about 1 team had to wait a quarter. What does a great team look like to you, and what do you contribute to making that happen?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): A great team trusts each other, shares knowledge and does honest reviews, and I contribute by running onboarding sessions and writing down our runbooks.

<sub>*heard: Contribute by running onboarding sessions and writing down their runbooks*</sub>

**Interviewer:** It's okay, there's no single right way to say it. Can you give a concrete example of something you did for the team?

<sub>*move `rephrase`, tone `encouraging` - weak answer: easier rephrase*</sub>

**Candidate** (strong): A great team trusts each other, shares knowledge and does honest reviews, and I contribute by running onboarding sessions and writing down our runbooks.

**Interviewer:** That's okay, nobody knows everything. How do you like to be managed, and what helps you do your best work?

<sub>*move `acknowledge_and_advance`, tone `encouraging` - weak after support: gap recorded, advancing*</sub>

**Candidate** (strong): I like clear goals with autonomy, regular one to ones and direct feedback, and I do my best work when I know why something matters.

<sub>*heard: Like clear goals with autonomy, regular one to ones and direct feedback*</sub>

**Interviewer:** Fair enough. And what hasn't worked, and how did you handle that?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** That mention of 1 team had to wait a quarter was interesting. If you joined, what would you want to focus on in your first few months?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): In the first month I'd learn the systems and meet the people, then pick a small reliability improvement, and by month three own an area and propose a plan.

<sub>*heard: In the first month they'd learn the systems and meet the people*</sub>

**Interviewer:** You mentioned 1 team had to wait a quarter. Tell me about a time you had to move forward on something with unclear requirements. How did you approach it?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): Product asked us to improve search, but nobody could say what better meant, and the deadline was a quarter away. I needed to turn a vague goal into something we could build and measure. I interviewed five users, defined a measurable target, a click-through rate on the first result, shipped a small experiment in two weeks, and agreed the next steps based on the results. The experiment lifted click-through by nine percent, product accepted the metric, and the full project was scoped from real evidence.

<sub>*heard: Interviewed 5 users, defined a measurable target, a click-through rate on the first result*</sub>

**Interviewer:** Makes sense. How did you check you were heading the right way?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

### Stage: candidate questions

**Interviewer:** I noted 1 team had to wait a quarter. That covers my side. What would you like to ask me about the role, the team or how this works?

<sub>*move `ask`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (cq): How is the team structured and who would I be working with day to day?

**Interviewer:** I can't give exact numbers or names here without risking getting them wrong, so ask the recruiting team for the current structure, and the hiring manager how the team works day to day. Anything else you'd like to ask before we wrap up?

<sub>*move `answer_candidate_question`, tone `neutral` - candidate question #1 answered generically (no invented facts)*</sub>

**Candidate** (cq): What would success look like in the first three months?

**Interviewer:** The job description and the hiring manager are the best sources. A good follow-up is to ask what a typical week looks like and what success would be after the first few months.

<sub>*move `answer_candidate_question`, tone `neutral` - candidate question #2 answered generically (no invented facts)*</sub>

**Candidate** (done): No, I think we've covered it all, thanks.

### Stage: done

**Interviewer:** I'll wrap up here. Thank you for your time, and take care.

<sub>*move `close`, tone `neutral` - no (more) candidate questions: close*</sub>
