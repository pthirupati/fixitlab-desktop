# Technical deep dive round, candidate: junior

*A junior engineer: hedged, partial answers.*

Interviewer engine v2, simulated candidate, 30 minute plan, seed 1. 33 interviewer turns, finished at 26% of the scheduled time. Notes in small italics are for reviewers (what the engine decided, and what it understood); the candidate never sees them.

### Stage: opening

**Interviewer:** Hello, and welcome. I'm Priya, Senior Engineer at FixitLab. How's your day going so far?

<sub>*move `ask` - opening / first question*</sub>

**Candidate** (greeting): I'm doing well, thanks for having me today.

**Interviewer:** We have about 30 minutes. I'd like to talk through some hands-on technical problems, going a level deeper where it's useful, then leave time for your questions. Does that work?

<sub>*move `ask` - greeting accepted: next opening question*</sub>

**Candidate** (greeting): Yes, that works for me, thank you.

### Stage: warmup

**Interviewer:** To start, what kind of systems or technology are you working with day to day?

<sub>*move `ask` - greeting accepted: next opening question*</sub>

**Candidate** (weak): I think day to day I run Kubernetes clusters on AWS. I haven't done that in much depth yet.

<sub>*heard: Think day to day they run Kubernetes clusters on AWS; Haven't done that in much depth yet*</sub>

**Interviewer:** Earlier you talked about Kubernetes. What's a technical problem you've enjoyed working on recently?

<sub>*move `acknowledge_and_advance`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (weak): I think i recently cut our deploy time from forty minutes to twelve by caching builds. I haven't done that in much depth yet.

**Interviewer:** No problem, think out loud if that helps. Start with the situation, in a sentence or two.

<sub>*move `rephrase`, tone `encouraging` - weak answer: easier rephrase*</sub>

**Candidate** (weak): Maybe i recently cut our deploy time from forty minutes to twelve by caching builds, I think.

### Stage: core

**Interviewer:** Understood, let's not dwell on it. In your own words, what are an SLI, an SLO and an error budget, and why do teams bother with them?

<sub>*move `acknowledge_and_advance`, tone `encouraging` - weak after support: gap recorded, advancing*</sub>

**Candidate** (weak): I think an SLI is a measurement of user experience. I haven't done that in much depth yet.

**Interviewer:** That's helpful, thank you. Give me an example SLI for a web API and how you'd compute it.

<sub>*move `probe`, tone `neutral` - flagged answer (stuffing/echo/copy): ask for a concrete example*</sub>

**Candidate** (weak): I'm not really sure, I think it depends on the situation.

<sub>*heard: Not really sure, they think it depends on the situation*</sub>

**Interviewer:** Yes, I see what you mean. Give me one real example, if you can.

<sub>*move `probe`, tone `neutral` - vague answer: probe*</sub>

**Candidate** (weak): I'm not really sure, I think it depends on the situation.

<sub>*heard: Not really sure, they think it depends on the situation*</sub>

**Interviewer:** Thanks, that's really useful context. What is a pod, and how is it different from a container and from a deployment?

<sub>*move `acknowledge_and_advance`, tone `neutral` - vague after probes: gap recorded, advancing*</sub>

**Candidate** (weak): I think a pod is the smallest deployable unit. I haven't done that in much depth yet.

<sub>*heard: Think a pod is the smallest deployable unit; Haven't done that in much depth yet*</sub>

**Interviewer:** Nothing wrong with saying so. Why would you ever put two containers in the same pod?

<sub>*move `rephrase`, tone `encouraging` - weak answer: easier rephrase*</sub>

**Candidate** (weak): Maybe a pod is the smallest deployable unit, I think.

<sub>*heard: Maybe a pod is the smallest deployable unit, they think*</sub>

**Interviewer:** It's okay, we can come back if there's time. What does a CI/CD pipeline do, and which stages would you put in one for a simple web service?

<sub>*move `acknowledge_and_advance`, tone `encouraging` - weak after support: gap recorded, advancing*</sub>

**Candidate** (weak): I think a pipeline builds the code. I haven't done that in much depth yet.

**Interviewer:** Alright, thanks. Which tests belong early in the pipeline and which later?

<sub>*move `probe`, tone `neutral` - flagged answer (stuffing/echo/copy): ask for a concrete example*</sub>

**Candidate** (weak): I'm not really sure, I think it depends on the situation.

<sub>*heard: Not really sure, they think it depends on the situation*</sub>

**Interviewer:** Alright, got it. What did that look like in a real situation?

<sub>*move `probe`, tone `neutral` - vague answer: probe*</sub>

**Candidate** (weak): I'm not really sure, I think it depends on the situation.

<sub>*heard: Not really sure, they think it depends on the situation*</sub>

**Interviewer:** Right, right. Let's explore another area together. You mentioned AWS. What's the trickiest problem you've had to solve with it?

<sub>*move `acknowledge_and_advance`, tone `neutral` - vague after probes: gap recorded, advancing*</sub>

**Candidate** (weak): I think the trickiest problem I had with AWS was a configuration change that quietly broke staging. I haven't done that in much depth yet.

<sub>*heard: Think the trickiest problem they had with AWS was a configuration change that quietly broke staging*</sub>

**Interviewer:** Right, thanks. What did you try first, and what did you learn from that?

<sub>*move `probe`, tone `neutral` - vague answer: probe*</sub>

**Candidate** (weak): I'm not really sure, I think it depends on the situation.

<sub>*heard: Not really sure, they think it depends on the situation*</sub>

**Interviewer:** Good to know. How would you show that with a real case?

<sub>*move `probe`, tone `neutral` - vague answer: probe*</sub>

**Candidate** (ok): I'm not really sure, I think it depends on the situation.

<sub>*heard: Not really sure, they think it depends on the situation*</sub>

**Interviewer:** Right. What makes a good alert, and how is that different from a good dashboard?

<sub>*move `acknowledge_and_advance`, tone `neutral` - vague after probes: gap recorded, advancing*</sub>

**Candidate** (weak): I think a good alert fires on a symptom users feel. I haven't done that in much depth yet.

<sub>*heard: Think a good alert fires on a symptom users feel; Haven't done that in much depth yet*</sub>

**Interviewer:** Okay. Tell me about an alert you'd delete, and why.

<sub>*move `probe`, tone `neutral` - vague answer: probe*</sub>

**Candidate** (weak): I'm not really sure, I think it depends on the situation.

<sub>*heard: Not really sure, they think it depends on the situation*</sub>

**Interviewer:** Okay, understood. What is one real instance of that?

<sub>*move `probe`, tone `neutral` - vague answer: probe*</sub>

**Candidate** (weak): I'm not really sure, I think it depends on the situation.

<sub>*heard: Not really sure, they think it depends on the situation*</sub>

**Interviewer:** Okay, that helps. Let's take a new direction. How does a Service route traffic to pods, and what are the different Service types?

<sub>*move `acknowledge_and_advance`, tone `neutral` - vague after probes: gap recorded, advancing*</sub>

**Candidate** (weak): I think a Service gives pods a stable virtual IP. I haven't done that in much depth yet.

<sub>*heard: Think a Service gives pods a stable virtual IP; Haven't done that in much depth yet*</sub>

**Interviewer:** No pressure here. A Service exists but has no endpoints. What do you check?

<sub>*move `rephrase`, tone `encouraging` - weak answer: easier rephrase*</sub>

**Candidate** (weak): Maybe a Service gives pods a stable virtual IP, I think.

<sub>*heard: Maybe a Service gives pods a stable virtual IP, they think*</sub>

**Interviewer:** That's all right, thanks anyway. You're on call and a page fires at three a.m. What do you do in the first ten minutes?

<sub>*move `acknowledge_and_advance`, tone `encouraging` - weak after support: gap recorded, advancing*</sub>

**Candidate** (weak): I think first I acknowledge the page. I haven't done that in much depth yet.

**Interviewer:** Thanks for walking me through that. How do you decide whether to escalate or keep investigating alone?

<sub>*move `probe`, tone `neutral` - flagged answer (stuffing/echo/copy): ask for a concrete example*</sub>

**Candidate** (weak): I'm not really sure, I think it depends on the situation.

<sub>*heard: Not really sure, they think it depends on the situation*</sub>

**Interviewer:** No pressure, we'll move on. How do you run a blameless postmortem that leads to real change instead of a document nobody reads?

<sub>*move `acknowledge_and_advance`, tone `encouraging` - weak after support: gap recorded, advancing*</sub>

**Candidate** (weak): I think i focus on the system. I haven't done that in much depth yet.

**Interviewer:** Okay, makes sense. What does a good action item look like compared with a weak one?

<sub>*move `probe`, tone `neutral` - flagged answer (stuffing/echo/copy): ask for a concrete example*</sub>

**Candidate** (weak): I'm not really sure, I think it depends on the situation.

<sub>*heard: Not really sure, they think it depends on the situation*</sub>

**Interviewer:** Okay, thanks. Can you make that more concrete, maybe with numbers or names?

<sub>*move `probe`, tone `neutral` - vague answer: probe*</sub>

**Candidate** (weak): I'm not really sure, I think it depends on the situation.

<sub>*heard: Not really sure, they think it depends on the situation*</sub>

**Interviewer:** That's clear. Now let me ask about something new. How would you load test a service before a big launch and decide whether it's ready?

<sub>*move `acknowledge_and_advance`, tone `neutral` - vague after probes: gap recorded, advancing*</sub>

**Candidate** (weak): I think i replay realistic traffic from production logs with the real shape. I haven't done that in much depth yet.

<sub>*heard: Think they replay realistic traffic from production logs with the real shape; Haven't done that in much depth yet*</sub>

**Interviewer:** Understood. What do you measure while the test runs, besides throughput?

<sub>*move `probe`, tone `neutral` - vague answer: probe*</sub>

**Candidate** (weak): I'm not really sure, I think it depends on the situation.

<sub>*heard: Not really sure, they think it depends on the situation*</sub>

**Interviewer:** Got it. Which concrete step came first?

<sub>*move `probe`, tone `neutral` - vague answer: probe*</sub>

**Candidate** (weak): I'm not really sure, I think it depends on the situation.

### Stage: candidate questions

**Interviewer:** Okay, fine. That covers my side. What would you like to ask me about the role, the team or how this works?

<sub>*move `ask`, tone `neutral` - vague after probes: gap recorded, advancing*</sub>

**Candidate** (cq): How is the team structured and who would I be working with day to day?

**Interviewer:** I can't give exact numbers or names here without risking getting them wrong, so ask the recruiting team for the current structure, and the hiring manager how the team works day to day. Anything else you'd like to ask before we wrap up?

<sub>*move `answer_candidate_question`, tone `neutral` - candidate question #1 answered generically (no invented facts)*</sub>

**Candidate** (cq): What would success look like in the first three months?

**Interviewer:** I'd rather not describe the day to day from memory. The hiring manager can walk you through a typical week and what they'd expect early on.

<sub>*move `answer_candidate_question`, tone `neutral` - candidate question #2 answered generically (no invented facts)*</sub>

**Candidate** (done): No, I think we've covered it all, thanks.

### Stage: done

**Interviewer:** It was great speaking with you. The team will share next steps shortly.

<sub>*move `close`, tone `neutral` - no (more) candidate questions: close*</sub>
