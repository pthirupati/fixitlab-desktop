# Technical deep dive round, candidate: offtopic smalltalk

*Opens three answers with small talk and off-topic chatter, then answers properly.*

Interviewer engine v2, simulated candidate, 30 minute plan, seed 1. 27 interviewer turns, finished at 31% of the scheduled time. Notes in small italics are for reviewers (what the engine decided, and what it understood); the candidate never sees them.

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

**Candidate** (strong): Day to day I run Kubernetes clusters on AWS, manage infrastructure with Terraform, and look after monitoring with Prometheus and Grafana for around forty services.

<sub>*heard: Look after monitoring with Prometheus and Grafana for around 40 services*</sub>

**Interviewer:** Good to know about Kubernetes. What's a technical problem you've enjoyed working on recently?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): I recently cut our deploy time from forty minutes to twelve by caching builds and parallelising tests, which I enjoyed because the whole team felt it.

<sub>*heard: Cut their deploy time from 40 minutes to 12 by caching builds and parallelising tests*</sub>

### Stage: core

**Interviewer:** I see, so you cut their deploy time from 40 minutes to 12 by caching builds and parallelising tests. How do you run a blameless postmortem that leads to real change instead of a document nobody reads?

<sub>*move `acknowledge_and_advance`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (smalltalk): Nice to meet you, how's your day going? Did you catch the match last night?

**Interviewer:** That's a bit outside what we're covering today. So, picking up where we were. How do you run a blameless postmortem that leads to real change?

<sub>*move `redirect`, tone `neutral` - off_topic: one line then redirect (not penalised)*</sub>

**Candidate** (smalltalk): Haha, the weather here has been terrible lately. Do you like working from the office?

**Interviewer:** That's one for after the call. On with it then. Briefly, how do you run a blameless postmortem that leads to real change instead of a document nobody reads?

<sub>*move `redirect`, tone `neutral` - off_topic: one line then redirect (not penalised)*</sub>

**Candidate** (smalltalk): That's funny. By the way, do you have any good coffee recommendations nearby?

**Interviewer:** Good question, though not one for this conversation. Right, let's carry on. In a sentence or two, how do you run a blameless postmortem that leads to real change instead of a document nobody reads?

<sub>*move `redirect`, tone `neutral` - off_topic: one line then redirect (not penalised)*</sub>

**Candidate** (strong): I focus on the system and process rather than who made the mistake, and write the timeline together with the people involved. Each review ends with action items that have a named owner, a due date and are tracked until done, and we look at several contributing factors, not one root cause.

<sub>*heard: Focus on the system and process rather than who made the mistake*</sub>

**Interviewer:** That's convincing. People keep making the same class of mistake. What does that tell you?

<sub>*move `probe`, tone `positive` - strong answer: escalate*</sub>

**Candidate** (strong): If people keep making the same class of mistake the system lets them, so I look for a guard rail such as a safer default or an automated check.

<sub>*heard: Look for a guard rail such as a safer default or an automated check*</sub>

**Interviewer:** I love how clearly you put that. Explain readiness, liveness and startup probes, and how misconfiguring them can cause an outage.

<sub>*move `acknowledge_and_advance`, tone `positive` - strong answer: advance*</sub>

**Candidate** (strong): Readiness decides whether a pod receives traffic, liveness decides whether to restart the container, and startup protects slow starting apps from being killed. A bad liveness probe that is too strict or checks a dependency can restart healthy pods and turn a blip into an outage.

<sub>*heard: Readiness decides whether a pod receives traffic, liveness decides whether to restart the container*</sub>

**Interviewer:** That's clear. Give me an example where a bad liveness probe made things worse.

<sub>*move `probe`, tone `neutral` - adequate but vague on specifics: probe*</sub>

**Candidate** (strong): A liveness probe hitting the database restarted every pod when the database slowed down, which made the outage much bigger.

<sub>*heard: A liveness probe hitting the database restarted every pod when the database slowed down*</sub>

**Interviewer:** Thanks for walking me through that. How do you handle secrets in a pipeline and in running applications?

<sub>*move `acknowledge_and_advance`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (strong): I keep secrets in a central store like Vault or a cloud secret manager, never in the repo, and inject them at runtime. Credentials are short-lived and rotated, pipelines scan for leaks, and logs mask secret values.

<sub>*heard: Keep secrets in a central store like Vault or a cloud secret manager, never in the repo*</sub>

**Interviewer:** Okay, that helps. How would you rotate a database password with zero downtime?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (strong): To rotate a database password with no downtime I support two valid credentials at once, roll the apps to the new one, then retire the old.

<sub>*heard: To rotate a database password with no downtime they support 2 valid credentials at once*</sub>

**Interviewer:** Sure, I follow. Okay, let us go to something different. How would you load test a service before a big launch and decide whether it's ready?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): I replay realistic traffic from production logs with the real shape and mix, then ramp until I find the saturation point where latency bends. I also check each dependency, the database and downstream services, because their limits usually show up before the service itself.

<sub>*heard: Replay realistic traffic from production logs with the real shape and mix; Check each dependency, the database and downstream services*</sub>

**Interviewer:** Noted. The service holds up but the database falls over. What now?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (strong): If the database falls over first I look at connection pooling, indexes and caching, and either fix the bottleneck or set a rate limit so the launch is protected.

<sub>*heard: If the database falls over first they look at connection pooling, indexes and caching*</sub>

**Interviewer:** Okay, makes sense. You mentioned Grafana. What's the trickiest problem you've had to solve with it?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): The trickiest problem I had with Grafana was a configuration change that quietly broke staging and cost us half a day, so I added a pre-merge check and a short runbook for the next person.

<sub>*heard: The trickiest problem they had with Grafana was a configuration change that quietly broke staging and cost them half*</sub>

**Interviewer:** Mm-hm, okay. How do requests and limits work, and what happens when a pod exceeds them?

<sub>*move `acknowledge_and_advance`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (strong): Requests are what the scheduler reserves for placement, and limits are enforced at runtime. A pod over its CPU limit is throttled, while over its memory limit it is OOMKilled, and the combination sets the QoS class, guaranteed, burstable or best effort.

<sub>*heard: Requests are what the scheduler reserves for placement*</sub>

**Interviewer:** Alright, got it. How would you right-size requests for a hundred existing workloads?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (strong): To right-size I collect usage over a few weeks, set requests near the typical peak, and use a vertical autoscaler's recommendations.

<sub>*heard: To right-size they collect usage over a few weeks, set requests near the typical peak*</sub>

**Interviewer:** Thanks for that. Let's turn to something else. You're asked to define SLOs for a checkout service with several dependencies. How would you go about it?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): I start from the user journeys, such as browse, add to cart and pay, and pick the critical path for the checkout. Then I look at each dependency's availability, since the composite is roughly the product, and agree targets and the time window with product and business stakeholders.

<sub>*heard: Start from the user journeys, such as browse, add to cart and pay*</sub>

**Interviewer:** Right. Product wants five nines. How do you respond?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (strong): For five nines I explain what that costs, about 26 seconds of downtime a month, and offer the target we can actually reach and the investment needed.

<sub>*heard: For 5 nines they explain what that costs, about 26 seconds of downtime a month*</sub>

**Interviewer:** Fair enough. So now, a different topic. What counts as toil, and how would you decide what to automate first?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): Toil is manual, repetitive work that scales with the service and leaves no lasting value, like restarting a stuck job every night. I decide what to automate by how often it happens, how long it takes and how risky it is, and I remember automation has maintenance cost too.

<sub>*heard: Decide what to automate by how often it happens, how long it takes and how risky it is*</sub>

**Interviewer:** Thanks, that's really useful context. Pick a toil example you'd leave alone, and say why.

<sub>*move `probe`, tone `neutral` - adequate but vague on specifics: probe*</sub>

**Candidate** (strong): I would leave a rare quarterly task alone, because the script would cost more to build and maintain than the hours it saves.

<sub>*heard: Would leave a rare quarterly task alone*</sub>

**Interviewer:** Makes sense. Walk me through how you'd run a major incident with several teams involved.

<sub>*move `acknowledge_and_advance`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (strong): I name an incident commander, a communications lead and a scribe, and split work into parallel streams, one mitigating and another investigating. We post stakeholder updates on a fixed cadence, every fifteen minutes, and I keep the commander out of the hands-on debugging.

<sub>*heard: Name an incident commander, a communications lead and a scribe; Post stakeholder updates on a fixed cadence, every 15 minutes*</sub>

**Interviewer:** I see. A senior executive joins the call and starts directing the fix. What do you do?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (strong): If a senior executive starts directing the fix I thank them, ask for their input through the commander, and keep roles clear so the team is not pulled in two directions.

### Stage: candidate questions

**Interviewer:** I appreciate you sharing that. That covers my side. What would you like to ask me about the role, the team or how this works?

<sub>*move `ask`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (smalltalk): Honestly, which football team do you support? Anyway, no real questions.

**Interviewer:** That's a good question, and I don't want to guess. I'd suggest asking the recruiting team, and the hiring manager if you speak with them. Anything else you'd like to ask before we wrap up?

<sub>*move `answer_candidate_question`, tone `neutral` - candidate question #1 answered generically (no invented facts)*</sub>

**Candidate** (done): No, that's all, thanks.

### Stage: done

**Interviewer:** Thanks for being so open today. We'll follow up with next steps soon.

<sub>*move `close`, tone `neutral` - no (more) candidate questions: close*</sub>
