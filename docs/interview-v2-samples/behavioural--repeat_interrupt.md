# Behavioural round, candidate: repeat interrupt

*Asks the interviewer to repeat questions and asks process questions.*

Interviewer engine v2, simulated candidate, 30 minute plan, seed 1. 19 interviewer turns, finished at 24% of the scheduled time. Notes in small italics are for reviewers (what the engine decided, and what it understood); the candidate never sees them.

### Stage: opening

**Interviewer:** Hi, I'm Priya, Engineering Manager at FixitLab. Thanks for making the time today. How are you doing?

<sub>*move `ask` - opening / first question*</sub>

**Candidate** (greeting): I'm doing well, thanks for having me today.

**Interviewer:** We have about 30 minutes. I'd like to go through a few real situations from your work, so I can understand how you operate, then leave time for your questions. Does that work?

<sub>*move `ask` - greeting accepted: next opening question*</sub>

**Candidate** (greeting): Yes, that works for me, thank you.

### Stage: warmup

**Interviewer:** To get started, tell me a little about your current role and what a typical week looks like.

<sub>*move `ask` - greeting accepted: next opening question*</sub>

**Candidate** (strong): I'm a senior SRE on a payments platform team, so a typical week is part project work like Terraform changes and part operations, including on-call and incident follow-ups.

<sub>*heard: A typical week is part project work like Terraform changes and part operations, including on-call and incident follow-ups*</sub>

### Stage: core

**Interviewer:** You mentioned Terraform. Tell me about a time you owned a problem end to end that nobody else wanted. What did you do?

<sub>*move `acknowledge_and_advance`, tone `neutral` - vague after probes: gap recorded, advancing*</sub>

**Candidate** (strong): Last year our batch jobs kept failing every weekend and nobody owned them, so on-call lost sleep about once a month. I volunteered to own the problem end to end and cut the weekend pages to zero within a quarter. I mapped the failures, found that three jobs shared one undersized database, moved them to a queue with retries and wrote a runbook for the rest. Weekend pages dropped from eleven a month to none in three months, and the team reclaimed about six hours a week.

<sub>*heard: Mapped the failures, found that 3 jobs shared one undersized database*</sub>

**Interviewer:** Mm-hm, okay. How did you decide it was worth your time?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** Thanks for that. Shifting gears a little. Tell me about a serious disagreement with a peer or another team that affected delivery. How did you handle it?

<sub>*move `acknowledge_and_advance`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (strong): Our team and the payments team disagreed about who should own retry logic, and it was delaying a launch by two weeks. As the tech lead on our side I needed to settle the ownership so we could ship on the committed date. I set up a short call with both leads, wrote down each side's concerns, proposed a shared library owned by payments with our tests, and agreed an interface in a document. We shipped five days late instead of three weeks, and the payments lead later reused the library for two other teams.

<sub>*heard: It was delaying a launch by 2 weeks; Shipped 5 days late instead of 3 weeks*</sub>

**Interviewer:** Okay, thanks. Looking back, what would you do differently in that disagreement?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** Okay, understood. Let's cover another area. Tell me about a significant failure you were accountable for. What happened, and what changed afterwards?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (meta): How long is this interview going to take?

**Interviewer:** Let me answer that. We have about 30 minutes in total, and I'll keep an eye on the clock. Shall we continue. What happened, and what changed afterwards?

<sub>*move `answer_candidate_question`, tone `neutral` - meta question answered generically*</sub>

**Candidate** (strong): I once pushed a database migration to production without testing it against a copy of real data, and it locked a table for twenty minutes. I was the owner of the change, so I had to restore service and make sure it could not happen again. I rolled back the migration, told support and the incident channel what happened, and ran a blameless review with the team where I took responsibility. Service recovered within thirty minutes, and we added a rehearsal step on a production sized copy that has caught four risky migrations since.

<sub>*heard: It locked a table for 20 minutes; Service recovered within 30 minutes*</sub>

**Interviewer:** Makes sense. Tell me about a time you had to deliver under an unrealistic deadline. What did you cut, and how did you decide?

<sub>*move `acknowledge_and_advance`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (repeat): Wait, can you rephrase the question? I didn't catch it.

**Interviewer:** Sorry about that, in brief. What did you cut, and how did you decide?

<sub>*move `repeat` - repeat_request #1: shorter rephrase*</sub>

**Candidate** (strong): We had six weeks to launch a partner integration that realistically needed ten, and the date was tied to a contract. I was the lead engineer and had to decide what to cut and still keep the launch safe. I split the work into must have and later, cut the admin dashboard and bulk import, kept monitoring and rollback, and told product and the partner exactly what the first version would include. We launched on the date with the core flow, no incidents in the first month, and delivered the cut items in the following quarter.

<sub>*heard: Had 6 weeks to launch a partner integration that realistically needed 10*</sub>

**Interviewer:** Yes, I see what you mean. Can you put a number or a concrete detail on that, so I can picture the impact?

<sub>*move `probe`, tone `neutral` - adequate but vague on specifics: probe*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** That's helpful, thank you. Tell me about the most stressful production incident you led. How did you keep yourself and others effective?

<sub>*move `acknowledge_and_advance`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (repeat): Hold on, could you say that again please? I missed it.

**Interviewer:** Sure, trimmed down. How did you keep yourself and others effective?

<sub>*move `repeat` - repeat_request #1: shorter rephrase*</sub>

**Candidate** (strong): A payment outage hit during a sale, with transactions failing at around forty percent and executives watching. I was the incident commander and had to restore service while keeping the team calm and focused. I split the team into mitigation and investigation, rolled back the last deploy within ten minutes, posted updates every fifteen minutes, and sent two tired engineers home to rest. Failures stopped in twelve minutes, we recovered about ninety percent of the failed orders, and the review led to a safer deploy gate.

<sub>*heard: Split the team into mitigation and investigation, rolled back the last deploy within 10 minutes, posted updates every 15 minutes*</sub>

**Interviewer:** Got it. What did you change afterwards so it would be less stressful next time?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

### Stage: candidate questions

**Interviewer:** Alright, got it. That's most of what I wanted to ask. What questions do you have for me about the role, the team or the process?

<sub>*move `ask`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (cq): How is the team structured and who would I be working with day to day?

**Interviewer:** I can't give exact numbers or names here without risking getting them wrong, so ask the recruiting team for the current structure, and the hiring manager how the team works day to day. Anything else you'd like to ask before we wrap up?

<sub>*move `answer_candidate_question`, tone `neutral` - candidate question #1 answered generically (no invented facts)*</sub>

**Candidate** (cq): What would success look like in the first three months?

**Interviewer:** The job description and the hiring manager are the best sources. A good follow-up is to ask what a typical week looks like and what success would be after the first few months.

<sub>*move `answer_candidate_question`, tone `neutral` - candidate question #2 answered generically (no invented facts)*</sub>

**Candidate** (done): No, I think we've covered it all, thanks.

### Stage: done

**Interviewer:** That concludes the interview. Thank you, and we'll be in touch.

<sub>*move `close`, tone `neutral` - no (more) candidate questions: close*</sub>
