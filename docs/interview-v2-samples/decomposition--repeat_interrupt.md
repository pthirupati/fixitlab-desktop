# decomposition round, candidate: repeat interrupt

*Asks the interviewer to repeat questions and asks process questions.*

Interviewer engine v2, simulated candidate, 30 minute plan, seed 1. 22 interviewer turns, finished at 19% of the scheduled time. Notes in small italics are for reviewers (what the engine decided, and what it understood); the candidate never sees them.

### Stage: opening

**Interviewer:** Hello, and welcome. I'm Priya, Staff Engineer at FixitLab. How's your day going so far?

<sub>*move `ask` - opening / first question*</sub>

**Candidate** (greeting): I'm doing well, thanks for having me today.

**Interviewer:** We have about 30 minutes. I'd like to take a large, vague problem and break it into parts you could actually build and check, then leave time for your questions. Does that work?

<sub>*move `ask` - greeting accepted: next opening question*</sub>

**Candidate** (greeting): Yes, that works for me, thank you.

### Stage: warmup

**Interviewer:** To start, what is a large piece of work you once split into smaller ones?

<sub>*move `ask` - greeting accepted: next opening question*</sub>

**Candidate** (strong): I would think it through step by step, consider the trade-offs, and choose the simplest option that meets the need.

<sub>*heard: Would think it through step by step, consider the trade-offs*</sub>

### Stage: core

**Interviewer:** I made a note of consider the trade-offs. A hospital says patients wait too long for a bed. How would you break that problem down?

<sub>*move `acknowledge_and_advance`, tone `neutral` - vague after probes: gap recorded, advancing*</sub>

**Candidate** (repeat): Sorry, can you repeat that?

**Interviewer:** No worries, quickly. How would you break that problem down?

<sub>*move `repeat` - repeat_request #1: shorter rephrase*</sub>

**Candidate** (strong): I would split the wait into the stages of arrival, decision to admit, finding a bed and discharge, then measure how long each takes. I would start with the largest delay, which I expect to be discharge.

<sub>*heard: Would split the wait into the stages of arrival, decision to admit, finding a bed and discharge*</sub>

**Interviewer:** Alright, got it. Which part would you attack first, and what tells you that?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** Thanks for that. A city wants road damage fixed faster. What are the parts, and in what order would you work on them?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): The parts are report, deduplicate by location, inspect, prioritise by safety and impact, and repair. I would first find where reports wait longest and only then decide what to build.

<sub>*heard: Would first find where reports wait longest and only then decide what to build*</sub>

**Interviewer:** Yes, I see what you mean. Crews are the real limit. How does your breakdown change?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** Noted. Move a company off a twenty-year-old order system without stopping sales. How do you break that down?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (repeat): Wait, can you rephrase the question? I didn't catch it.

**Interviewer:** Let me say it again, simpler. How do you break that down?

<sub>*move `repeat` - repeat_request #1: shorter rephrase*</sub>

**Candidate** (strong): I would slice the system by capability and move one at a time behind a routing layer, running old and new in parallel and comparing results. Every step keeps a rollback to the old path.

<sub>*heard: Would slice the system by capability and move one at a time behind a routing layer*</sub>

**Interviewer:** Okay, thanks. The two systems disagree about a number. Which wins, and how do you find out?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** That's helpful, thank you. A bank's fraud reviewers cannot keep up with their alerts. Break the problem into parts.

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): I would separate detection from review, then look at which alerts are real and how long each review takes. I would prioritise by risk score and keep sampling the low scores so we see what is missed.

<sub>*heard: Would separate detection from review*</sub>

**Interviewer:** Makes sense. How would you check that fewer alerts did not mean more fraud?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** Alright. Let's change track. A delivery company says parcels arrive late and nobody knows why. How do you take that apart?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): I would split the journey into warehouse, sorting, route planning and the driver, then use scan timestamps to see where time goes. Then I would test one cause on a sample of late parcels before changing anything.

<sub>*heard: Would split the journey into warehouse, sorting, route planning and the driver*</sub>

**Interviewer:** Okay. Half the timestamps are missing. What do you do?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** Right, right. Let's go somewhere new. You have to route thousands of support messages a day to the right team. Break it into pieces.

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (repeat): Sorry, can you repeat that?

**Interviewer:** Sorry, let me be briefer. Break it into pieces?

<sub>*move `repeat` - repeat_request #1: shorter rephrase*</sub>

**Candidate** (strong): I would define the categories and owning teams first, then a classifier, a human fallback for unsure messages and a routing step. I would measure accuracy on a labelled sample every week.

<sub>*heard: Would define the categories and owning teams first; Would measure accuracy on a labelled sample every week*</sub>

**Interviewer:** Fair enough. Two teams claim the same message. How does your design cope?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

### Stage: candidate questions

**Interviewer:** Right. That's most of what I wanted to ask. What questions do you have for me about the role, the team or the process?

<sub>*move `ask`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (cq): How is the team structured and who would I be working with day to day?

**Interviewer:** Good thing to want to know. I'd rather you get the real team structure from the hiring manager than a rough picture from me. Anything else you'd like to ask before we wrap up?

<sub>*move `answer_candidate_question`, tone `neutral` - candidate question #1 answered generically (no invented facts)*</sub>

**Candidate** (cq): What would success look like in the first three months?

**Interviewer:** I'd rather not describe the day to day from memory. The hiring manager can walk you through a typical week and what they'd expect early on.

<sub>*move `answer_candidate_question`, tone `neutral` - candidate question #2 answered generically (no invented facts)*</sub>

**Candidate** (done): No, I think we've covered it all, thanks.

### Stage: done

**Interviewer:** That's a good place to stop. Thanks for your time, and the team will follow up on next steps.

<sub>*move `close`, tone `neutral` - no (more) candidate questions: close*</sub>
