# Behavioural round, candidate: strong senior

*A strong senior engineer answering every question well.*

Interviewer engine v2, simulated candidate, 30 minute plan, seed 1. 16 interviewer turns, finished at 22% of the scheduled time. Notes in small italics are for reviewers (what the engine decided, and what it understood); the candidate never sees them.

### Stage: opening

**Interviewer:** Hello, and welcome. I'm Priya, Engineering Manager at FixitLab. How's your day going so far?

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

**Interviewer:** Terraform stood out to me. Tell me about a time you owned a problem end to end that nobody else wanted. What did you do?

<sub>*move `acknowledge_and_advance`, tone `neutral` - vague after probes: gap recorded, advancing*</sub>

**Candidate** (strong): Last year our batch jobs kept failing every weekend and nobody owned them, so on-call lost sleep about once a month. I volunteered to own the problem end to end and cut the weekend pages to zero within a quarter. I mapped the failures, found that three jobs shared one undersized database, moved them to a queue with retries and wrote a runbook for the rest. Weekend pages dropped from eleven a month to none in three months, and the team reclaimed about six hours a week.

<sub>*heard: Mapped the failures, found that 3 jobs shared one undersized database*</sub>

**Interviewer:** Right, thanks. How did you decide it was worth your time?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** Okay, thanks. Okay, let's move to the next one. Tell me about a serious disagreement with a peer or another team that affected delivery. How did you handle it?

<sub>*move `acknowledge_and_advance`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (strong): Our team and the payments team disagreed about who should own retry logic, and it was delaying a launch by two weeks. As the tech lead on our side I needed to settle the ownership so we could ship on the committed date. I set up a short call with both leads, wrote down each side's concerns, proposed a shared library owned by payments with our tests, and agreed an interface in a document. We shipped five days late instead of three weeks, and the payments lead later reused the library for two other teams.

<sub>*heard: It was delaying a launch by 2 weeks; Shipped 5 days late instead of 3 weeks*</sub>

**Interviewer:** That's clear. Looking back, what would you do differently in that disagreement?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** That's helpful, thank you. Tell me about a significant failure you were accountable for. What happened, and what changed afterwards?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): I once pushed a database migration to production without testing it against a copy of real data, and it locked a table for twenty minutes. I was the owner of the change, so I had to restore service and make sure it could not happen again. I rolled back the migration, told support and the incident channel what happened, and ran a blameless review with the team where I took responsibility. Service recovered within thirty minutes, and we added a rehearsal step on a production sized copy that has caught four risky migrations since.

<sub>*heard: It locked a table for 20 minutes; Service recovered within 30 minutes*</sub>

**Interviewer:** Sure, I follow. Tell me about a time you changed direction because of what customers or users actually needed.

<sub>*move `acknowledge_and_advance`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (strong): Our support team told me customers were abandoning the onboarding flow, and our assumption was that the form was too long. I was responsible for the onboarding service and wanted to find the real reason before building anything. I listened to twelve support calls, looked at drop-off by step, and discovered that the verification email took ten minutes to arrive, so I rebuilt the email path with a queue. Verification time fell to under thirty seconds and completed sign-ups rose by 18 percent in the next month.

<sub>*heard: Verification time fell to under 30 seconds and completed sign-ups rose by 18% in the next month*</sub>

**Interviewer:** Good to know. How did you find out what they really needed?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** Noted. Let's go somewhere new. Tell me about the most stressful production incident you led. How did you keep yourself and others effective?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): A payment outage hit during a sale, with transactions failing at around forty percent and executives watching. I was the incident commander and had to restore service while keeping the team calm and focused. I split the team into mitigation and investigation, rolled back the last deploy within ten minutes, posted updates every fifteen minutes, and sent two tired engineers home to rest. Failures stopped in twelve minutes, we recovered about ninety percent of the failed orders, and the review led to a safer deploy gate.

<sub>*heard: Split the team into mitigation and investigation, rolled back the last deploy within 10 minutes, posted updates every 15 minutes*</sub>

**Interviewer:** Alright, got it. What did you change afterwards so it would be less stressful next time?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

### Stage: candidate questions

**Interviewer:** Right. That's most of what I wanted to ask. What questions do you have for me about the role, the team or the process?

<sub>*move `ask`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (cq): How is the team structured and who would I be working with day to day?

**Interviewer:** I can't give exact numbers or names here without risking getting them wrong, so ask the recruiting team for the current structure, and the hiring manager how the team works day to day. Anything else you'd like to ask before we wrap up?

<sub>*move `answer_candidate_question`, tone `neutral` - candidate question #1 answered generically (no invented facts)*</sub>

**Candidate** (cq): What would success look like in the first three months?

**Interviewer:** The job description and the hiring manager are the best sources. A good follow-up is to ask what a typical week looks like and what success would be after the first few months.

<sub>*move `answer_candidate_question`, tone `neutral` - candidate question #2 answered generically (no invented facts)*</sub>

**Candidate** (done): No, I think we've covered it all, thanks.

### Stage: done

**Interviewer:** It was great speaking with you. The team will share next steps shortly.

<sub>*move `close`, tone `neutral` - no (more) candidate questions: close*</sub>
