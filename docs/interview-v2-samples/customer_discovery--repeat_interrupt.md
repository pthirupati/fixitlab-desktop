# customer_discovery round, candidate: repeat interrupt

*Asks the interviewer to repeat questions and asks process questions.*

Interviewer engine v2, simulated candidate, 30 minute plan, seed 1. 21 interviewer turns, finished at 20% of the scheduled time. Notes in small italics are for reviewers (what the engine decided, and what it understood); the candidate never sees them.

### Stage: opening

**Interviewer:** Hello, and welcome. I'm Priya, Solutions Lead at FixitLab. How's your day going so far?

<sub>*move `ask` - opening / first question*</sub>

**Candidate** (greeting): I'm doing well, thanks for having me today.

**Interviewer:** We have about 30 minutes. I'd like to role-play a first meeting, with me as the customer and you working out what I really need, then leave time for your questions. Does that work?

<sub>*move `ask` - greeting accepted: next opening question*</sub>

**Candidate** (greeting): Yes, that works for me, thank you.

### Stage: warmup

**Interviewer:** Before we start, who is the most demanding customer or user you have worked with?

<sub>*move `ask` - greeting accepted: next opening question*</sub>

**Candidate** (strong): I would think it through step by step, consider the trade-offs, and choose the simplest option that meets the need.

<sub>*heard: Would think it through step by step, consider the trade-offs*</sub>

### Stage: core

**Interviewer:** I took note of consider the trade-offs. I'm your customer. Our support team is drowning in tickets and my boss says to use AI. Where do you start?

<sub>*move `acknowledge_and_advance`, tone `neutral` - vague after probes: gap recorded, advancing*</sub>

**Candidate** (repeat): Sorry, can you repeat that?

**Interviewer:** Sure, let me rephrase that. Where do you start?

<sub>*move `repeat` - repeat_request #1: shorter rephrase*</sub>

**Candidate** (strong): Before suggesting anything I would ask how many tickets arrive, what kind they are and how long they take, and sit with the agents for a shift. Then I would agree a success metric and a baseline, so we know whether anything improves.

<sub>*heard: Know whether anything improves*</sub>

**Interviewer:** Good to know. I say I need it live in two weeks. How do you answer me?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** Understood. Our data cannot leave our network and our security review takes a quarter. Can you still help us?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): Yes, I think so, but first I need to know which data the rule covers and what the policy requires. I would design something that runs on your network and start the security review early, in parallel with a prototype on fake data.

<sub>*heard: Would design something that runs on your network and start the security review early*</sub>

**Interviewer:** Okay, that helps. What would you need to know about that rule?

<sub>*move `probe`, tone `neutral` - adequate but vague on specifics: probe*</sub>

**Candidate** (strong): I would ask who owns the rule and whether anonymised data is treated differently.

<sub>*heard: Would ask who owns the rule and whether anonymised data is treated differently*</sub>

**Interviewer:** Got it. I have budget for one of my three problems. Help me choose.

<sub>*move `acknowledge_and_advance`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (strong): I would put the three problems side by side on value, cost and effort, then check whether the data exists for each. After that you decide, and I would say plainly what you give up with each option.

<sub>*heard: Would put the 3 problems side by side on value, cost and effort*</sub>

**Interviewer:** Thanks, that's really useful context. My favourite is the least feasible. How do you tell me?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** Mm-hm, okay. We are out of time. Tell me what you heard and what happens next.

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): What I heard is that you need the support queue under control, and these are the open questions I still have to confirm. Next, I will send a short summary by Friday and you will name an owner for the data.

<sub>*heard: What they heard is that you need the support queue under control*</sub>

**Interviewer:** I see. I disagree with your summary. What do you do?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** Fair enough. Thanks, now let me ask about something different. I run the team that has to use this, and nobody asked us. We don't want it. Over to you.

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (meta): How long is this interview going to take?

**Interviewer:** Happy to share what I can. We have about 30 minutes in total, and I'll keep an eye on the clock. Back to it then. Over to you?

<sub>*move `answer_candidate_question`, tone `neutral` - meta question answered generically*</sub>

**Candidate** (strong): First I would listen and ask your team to tell me their concerns, because they know the work. Then I would involve them in the design and agree a small trial they can opt out of.

<sub>*heard: First they would listen and ask your team to tell them their concerns*</sub>

**Interviewer:** Right, thanks. I say the last tool made our days worse. What now?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** Okay, thanks. I want a dashboard with every number we have. That is the whole request. What do you say to me?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): I would ask which decision the dashboard should help with and who will use it each week. Then I would build a small first version with a few numbers and see whether it changes what people do.

<sub>*heard: Would ask which decision the dashboard should help with and who will use it each week*</sub>

**Interviewer:** Alright, got it. I insist I want all of it. How do you respond?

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

**Interviewer:** I'll wrap up here. Thank you for your time, and take care.

<sub>*move `close`, tone `neutral` - no (more) candidate questions: close*</sub>
