# Bar raiser round, candidate: repeat interrupt

*Asks the interviewer to repeat questions and asks process questions.*

Interviewer engine v2, simulated candidate, 30 minute plan, seed 1. 26 interviewer turns, finished at 34% of the scheduled time. Notes in small italics are for reviewers (what the engine decided, and what it understood); the candidate never sees them.

### Stage: opening

**Interviewer:** Hi, I'm Priya, Bar Raiser at FixitLab. Thanks for making the time today. How are you doing?

<sub>*move `ask` - opening / first question*</sub>

**Candidate** (greeting): I'm doing well, thanks for having me today.

**Interviewer:** We have about 30 minutes. I'd like to explore how you handle ambiguity, tough calls and standards, using examples from your own experience, then leave time for your questions. Does that work?

<sub>*move `ask` - greeting accepted: next opening question*</sub>

**Candidate** (greeting): Yes, that works for me, thank you.

### Stage: warmup

**Interviewer:** To begin, what's a piece of work from the last year that you're proud of?

<sub>*move `ask` - greeting accepted: next opening question*</sub>

**Candidate** (strong): I'm proud of moving our deployments to a canary process, which cut failed releases by about half over the year and gave the team confidence to ship daily.

<sub>*heard: Proud of moving their deployments to a canary process*</sub>

### Stage: core

**Interviewer:** Okay. Let's go to a different area. Tell me about a time you had to deliver something important when the goal was unclear and nobody could tell you what good looked like.

<sub>*move `acknowledge_and_advance`, tone `neutral` - vague after probes: gap recorded, advancing*</sub>

**Candidate** (strong): Product asked us to improve search, but nobody could say what better meant, and the deadline was a quarter away. I needed to turn a vague goal into something we could build and measure. I interviewed five users, defined a measurable target, a click-through rate on the first result, shipped a small experiment in two weeks, and agreed the next steps based on the results. The experiment lifted click-through by nine percent, product accepted the metric, and the full project was scoped from real evidence.

<sub>*heard: Interviewed 5 users, defined a measurable target, a click-through rate on the first result*</sub>

**Interviewer:** Alright, thanks. How did you decide when you knew enough to commit to a direction?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** I appreciate you sharing that. What's the hardest decision you've made with incomplete information, and what was the outcome?

<sub>*move `acknowledge_and_advance`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (strong): We had to decide whether to rebuild our job scheduler or adopt an open source one, with limited data and a launch coming. As the technical owner I had to make the call and own the result. I listed the options, ran a two-day spike on each, wrote the risks and a reversal plan, consulted the on-call team, and chose the open source scheduler with a thin wrapper. We launched on time, and a year later the wrapper made a switch easy when we outgrew it.

<sub>*heard: Listed the options, ran a 2-day spike on each, wrote the risks and a reversal plan, consulted the on-call team*</sub>

**Interviewer:** Okay, that's very clear. Knowing what you know now, would you decide the same way?

<sub>*move `probe`, tone `positive` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** Right. Let me ask about something different. Tell me about a time you strongly disagreed with a decision from leadership, then committed and made it work. How did you handle both parts?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): Leadership decided to migrate to a new cloud region in one quarter, and I believed the timeline was too tight for our stateful services. I had to give my honest view, and then, if the decision stood, make it succeed. I presented the risks with a data migration estimate and an alternative phasing, and when the decision stayed, I committed, planned the cutover in stages and rehearsed twice. The migration finished two weeks late but without data loss, and leadership adopted the phased approach for later migrations.

<sub>*heard: Leadership decided to migrate to a new cloud region in one quarter; The migration finished 2 weeks late*</sub>

**Interviewer:** Right, right. How did you speak up before the decision was made?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** Okay, that helps. Let's go somewhere new. Tell me about a time you held a standard that cost you time, popularity or a deadline. Why did you hold it?

<sub>*move `acknowledge_and_advance`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (strong): A senior stakeholder asked us to skip security review for a feature so it could launch for a customer demo. I was the reviewer and I believed the missing review put customer data at risk. I explained the specific risk, offered a reduced-scope launch with the review running in parallel, and held the line on the data exposure part. The demo went ahead with a smaller scope, the review found a real flaw that we fixed before launch, and the stakeholder thanked us later.

<sub>*heard: Was the reviewer and they believed the missing review put customer data at risk*</sub>

**Interviewer:** Fair enough. Help me picture it, what was happening at the time and what was your part?

<sub>*move `probe`, tone `neutral` - adequate but vague on specifics: probe*</sub>

**Candidate** (strong): I try to hold a standard while offering a way to still meet the real goal.

<sub>*heard: Try to hold a standard while offering a way to still meet the real goal*</sub>

**Interviewer:** Right, thanks. Tell me about a time you had to trade short-term delivery against long-term health. How did you make the call, and who did you bring along?

<sub>*move `acknowledge_and_advance`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (meta): How long is this interview going to take?

**Interviewer:** That's reasonable to want to know. We have about 30 minutes in total, and I'll keep an eye on the clock. So, picking up where we were. How did you make the call, and who did you bring along?

<sub>*move `answer_candidate_question`, tone `neutral` - meta question answered generically*</sub>

**Candidate** (strong): We were pressured to keep shipping features while our test suite took an hour and became flaky. I had to make the case for investing a sprint in the test platform and bring people along. I measured the cost in lost engineer hours, proposed a time-boxed sprint with a clear target, got product to agree on a smaller feature scope and shared weekly progress. The suite dropped to fifteen minutes and flakiness fell sharply, and feature throughput recovered within two sprints.

<sub>*heard: The suite dropped to 15 minutes and flakiness fell sharply*</sub>

**Interviewer:** That's helpful, thank you. How did you measure whether the longer-term choice paid off?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** Understood. Tell me about a time you raised the standard for a team, through a hire, a practice or a decision. What changed afterwards?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (meta): Is there a coding part in this round?

**Interviewer:** Glad you asked. You can ask me to repeat or clarify anything, that's perfectly normal. Right, let's carry on. What changed afterwards?

<sub>*move `answer_candidate_question`, tone `neutral` - meta question answered generically*</sub>

**Candidate** (strong): Our team had no consistent code review standard, and incidents often came from changes nobody had really read. I wanted to raise the quality bar without slowing people down. I wrote a short review checklist with the team, added automated checks for tests and linting, and led the first month of reviews myself to model good comments. Change related incidents fell by about a third in two quarters, and the checklist was adopted by two neighbouring teams.

<sub>*heard: Wrote a short review checklist with the team, added automated checks for tests and linting*</sub>

**Interviewer:** Alright, got it. What changed as a result, and how did you measure it?

<sub>*move `probe`, tone `neutral` - adequate but vague on specifics: probe*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** Thanks for that. Shifting gears a little. Tell me about a time you removed complexity from a system or process that everyone else had accepted. How did you build the case?

<sub>*move `acknowledge_and_advance`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (strong): Our deployment process had fourteen manual steps that everyone had accepted as the way things were done. I wanted to cut it to something one person could run safely in minutes. I timed each step, showed the team that nine added no safety, replaced them with a script and a check, and ran it alongside the old process for two weeks before switching. Deploy time fell from about ninety minutes to twelve, and failed deployments dropped by half.

<sub>*heard: Timed each step, showed the team that 9 added no safety, replaced them with a script and a check*</sub>

**Interviewer:** Thanks for walking me through that. What did you lose by simplifying, if anything?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** Sure, I follow. Tell me about a time you had to rebuild trust after something went wrong between you and another team. What did you do?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): Our team missed a promised delivery to the data team and they stopped believing our estimates. I needed to rebuild trust and make our commitments reliable again. I apologised plainly, shared a realistic plan with weekly check-ins, delivered a small piece early, and flagged slips the moment I knew rather than at the deadline. Within two months they were relying on our dates again and invited us into their planning.

<sub>*heard: Flagged slips the moment they knew rather than at the deadline*</sub>

**Interviewer:** Okay, fine. What was the outcome in the end, and what told you that?

<sub>*move `probe`, tone `neutral` - adequate but vague on specifics: probe*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** Okay, thanks. What did you personally do, as opposed to what the team did?

<sub>*move `probe`, tone `neutral` - vague answer: probe*</sub>

**Candidate** (ok): I think that covers the main points on that one.

### Stage: candidate questions

**Interviewer:** That's clear. That's most of what I wanted to ask. What questions do you have for me about the role, the team or the process?

<sub>*move `ask`, tone `neutral` - vague after probes: gap recorded, advancing*</sub>

**Candidate** (cq): How is the team structured and who would I be working with day to day?

**Interviewer:** I can't give exact numbers or names here without risking getting them wrong, so ask the recruiting team for the current structure, and the hiring manager how the team works day to day. Anything else you'd like to ask before we wrap up?

<sub>*move `answer_candidate_question`, tone `neutral` - candidate question #1 answered generically (no invented facts)*</sub>

**Candidate** (cq): What would success look like in the first three months?

**Interviewer:** The job description and the hiring manager are the best sources. A good follow-up is to ask what a typical week looks like and what success would be after the first few months.

<sub>*move `answer_candidate_question`, tone `neutral` - candidate question #2 answered generically (no invented facts)*</sub>

**Candidate** (done): No, I think we've covered it all, thanks.

### Stage: done

**Interviewer:** I appreciate the time you gave today. Expect a note from the recruiting team about next steps.

<sub>*move `close`, tone `neutral` - no (more) candidate questions: close*</sub>
