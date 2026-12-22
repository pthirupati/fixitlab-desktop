# Recruiter screen round, candidate: repeat interrupt

*Asks the interviewer to repeat questions and asks process questions.*

Interviewer engine v2, simulated candidate, 30 minute plan, seed 1. 27 interviewer turns, finished at 25% of the scheduled time. Notes in small italics are for reviewers (what the engine decided, and what it understood); the candidate never sees them.

### Stage: opening

**Interviewer:** Hello, and welcome. I'm Priya, Talent Partner at FixitLab. How's your day going so far?

<sub>*move `ask` - opening / first question*</sub>

**Candidate** (greeting): I'm doing well, thanks for having me today.

**Interviewer:** We have about 30 minutes. I'd like to cover your background, what you're looking for, and a few practical points like timing and logistics, then leave time for your questions. Does that work?

<sub>*move `ask` - greeting accepted: next opening question*</sub>

**Candidate** (greeting): Yes, that works for me, thank you.

### Stage: warmup

**Interviewer:** To start, tell me a little about yourself and what you've been working on recently.

<sub>*move `ask` - greeting accepted: next opening question*</sub>

**Candidate** (strong): I'm a platform engineer with about eight years of experience, mostly running Kubernetes and Terraform on AWS for around forty services. Right now I lead a small SRE team and I mostly work on reliability, deploys and on-call tooling.

<sub>*heard: Platform engineer with about 8 years of experience, mostly running Kubernetes and Terraform on AWS for around 40 services*</sub>

### Stage: core

**Interviewer:** I made a note of Kubernetes. Walk me through your current role. What do you own, and what does a typical week look like?

<sub>*move `acknowledge_and_advance`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (meta): How long is this interview going to take?

**Interviewer:** Good question. We have about 30 minutes in total, and I'll keep an eye on the clock. Back to it then. What do you own, and what does a typical week look like?

<sub>*move `answer_candidate_question`, tone `neutral` - meta question answered generically*</sub>

**Candidate** (strong): I lead a four person SRE team that owns the Kubernetes platform and on-call for our payments services, and in a typical week I do reviews, planning and a couple of hands-on projects like Terraform changes.

<sub>*heard: Leads a 4 person SRE team that owns the Kubernetes platform and on-call for their payments services*</sub>

**Interviewer:** Fair enough. What have you changed or improved in that role?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** Okay, understood. Time to look at another side of things. What's drawing you to this role in particular?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (repeat): Pardon, come again?

**Interviewer:** Let me say it again, simpler. Put simply: what's drawing you to this role in particular?

<sub>*move `repeat` - repeat_request #1: shorter rephrase*</sub>

**Candidate** (strong): I want a bigger platform with more scale, and this role's focus on reliability and the team around it is what I am looking for in the next step.

<sub>*heard: Want a bigger platform with more scale*</sub>

**Interviewer:** Okay. What would make you decide this was the wrong move?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** Thanks, that's really useful context. What's prompting you to look at a change right now?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): I'm not leaving anything bad, I've learned a lot here but I'm looking for more growth and scope, which isn't available in my current team.

<sub>*heard: Not leaving anything bad, they've learned a lot here; Looking for more growth and scope*</sub>

**Interviewer:** Got it. Okay, let us go to something different. What's your notice period, and is there any flexibility on your start date?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): My notice period is sixty days, and I could negotiate it down to thirty with a handover.

<sub>*heard: My notice period is 60 days; Could negotiate it down to 30 with a handover*</sub>

**Interviewer:** I appreciate you sharing that. So we can make sure we're aligned, what are your compensation expectations? A rough range is perfectly fine.

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (meta): Is there a coding part in this round?

**Interviewer:** Okay, here's how it works. You can ask me to repeat or clarify anything, that's perfectly normal. Okay, back on track. We can make sure we're aligned, what are your compensation expectations?

<sub>*move `answer_candidate_question`, tone `neutral` - meta question answered generically*</sub>

**Candidate** (strong): I'm expecting somewhere between 35 and 40 lakhs total, but I'm flexible depending on the whole package and the scope of the role.

<sub>*heard: Expecting somewhere between 35 and 40 lakhs total; Flexible depending on the whole package and the scope of the role*</sub>

**Interviewer:** Alright, thanks. Do you have the right to work in the country this role is based in, or would you need sponsorship?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): Yes, I'm a citizen and authorised to work here, so no sponsorship is needed.

<sub>*heard: Citizen and authorised to work here*</sub>

**Interviewer:** Sure, I follow. Let me ask about something different. How do you feel about where this role is based and how often the team works on site?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): Hybrid works well for me, I'm based in Bangalore and happy to be in the office two or three days a week.

<sub>*heard: Hybrid works well for me*</sub>

**Interviewer:** Thanks for walking me through that. What kind of team environment do you do your best work in?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): I do my best work in a collaborative team with autonomy, quick feedback and a calm pace during normal times, and good incident reviews.

<sub>*heard: Good incident reviews*</sub>

**Interviewer:** Noted. And what kind of environment has not worked for you?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** That's helpful, thank you. Apart from notice, are there any dates or constraints we should know about for interviews or a start?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): Nothing major, I have a family event in two weeks, otherwise I can interview and start flexibly.

<sub>*heard: Nothing major, they have a family event in 2 weeks, otherwise they can interview and start flexibly*</sub>

**Interviewer:** Yes, I see what you mean. Are you speaking with other companies at the moment, and roughly where are you in those conversations?

<sub>*move `acknowledge_and_advance`, tone `neutral` - vague after probes: gap recorded, advancing*</sub>

**Candidate** (strong): I'm talking to two other companies, one at the final round and one early, so I'd be able to decide in about three weeks.

<sub>*heard: Be able to decide in about 3 weeks*</sub>

**Interviewer:** That's clear. What's your understanding of the role so far, and is there anything you'd like me to clarify?

<sub>*move `acknowledge_and_advance`, tone `neutral` - vague after probes: gap recorded, advancing*</sub>

**Candidate** (repeat): Wait, can you rephrase the question? I didn't catch it.

**Interviewer:** Happy to repeat it. What's your understanding of the role so far, and is there anything?

<sub>*move `repeat` - repeat_request #1: shorter rephrase*</sub>

**Candidate** (strong): My understanding is that it's about running and improving the reliability of a Kubernetes platform, with on-call, and I'd like to know more about the team's size.

<sub>*heard: My understanding is that it's about running and improving the reliability of a Kubernetes platform, with on-call*</sub>

**Interviewer:** I picked up on Kubernetes. In a sentence or two, what do you think you'd bring to this role that other candidates might not?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (repeat): Pardon, come again?

**Interviewer:** Sorry about that, in brief. In a sentence or two, what do you think you'd bring to?

<sub>*move `repeat` - repeat_request #1: shorter rephrase*</sub>

**Candidate** (strong): I bring calm incident leadership and the habit of automating away toil, for example I removed around fifteen hours of weekly manual work with scripts.

### Stage: candidate questions

**Interviewer:** I see. That covers my side. What would you like to ask me about the role, the team or how this works?

<sub>*move `ask`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (cq): How is the team structured and who would I be working with day to day?

**Interviewer:** I can't give exact numbers or names here without risking getting them wrong, so ask the recruiting team for the current structure, and the hiring manager how the team works day to day. Anything else you'd like to ask before we wrap up?

<sub>*move `answer_candidate_question`, tone `neutral` - candidate question #1 answered generically (no invented facts)*</sub>

**Candidate** (cq): What would success look like in the first three months?

**Interviewer:** I'd rather not describe the day to day from memory. The hiring manager can walk you through a typical week and what they'd expect early on.

<sub>*move `answer_candidate_question`, tone `neutral` - candidate question #2 answered generically (no invented facts)*</sub>

**Candidate** (done): No, I think we've covered it all, thanks.

### Stage: done

**Interviewer:** That concludes the interview. Thank you, and we'll be in touch.

<sub>*move `close`, tone `neutral` - no (more) candidate questions: close*</sub>
