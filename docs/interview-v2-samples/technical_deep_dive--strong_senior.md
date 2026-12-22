# Technical deep dive round, candidate: strong senior

*A strong senior engineer answering every question well.*

Interviewer engine v2, simulated candidate, 30 minute plan, seed 1. 26 interviewer turns, finished at 29% of the scheduled time. Notes in small italics are for reviewers (what the engine decided, and what it understood); the candidate never sees them.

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

**Interviewer:** That mention of Kubernetes was interesting. What's a technical problem you've enjoyed working on recently?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): I recently cut our deploy time from forty minutes to twelve by caching builds and parallelising tests, which I enjoyed because the whole team felt it.

<sub>*heard: Cut their deploy time from 40 minutes to 12 by caching builds and parallelising tests*</sub>

### Stage: core

**Interviewer:** I see. Time to look at another side of things. You're asked to define SLOs for a checkout service with several dependencies. How would you go about it?

<sub>*move `acknowledge_and_advance`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (strong): I start from the user journeys, such as browse, add to cart and pay, and pick the critical path for the checkout. Then I look at each dependency's availability, since the composite is roughly the product, and agree targets and the time window with product and business stakeholders.

<sub>*heard: Start from the user journeys, such as browse, add to cart and pay*</sub>

**Interviewer:** Mm-hm, okay. Product wants five nines. How do you respond?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (strong): For five nines I explain what that costs, about 26 seconds of downtime a month, and offer the target we can actually reach and the investment needed.

<sub>*heard: For 5 nines they explain what that costs, about 26 seconds of downtime a month*</sub>

**Interviewer:** Okay. Moving to the next area. How would you upgrade a production cluster to a new minor version with minimal risk?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): I read the release notes and check deprecated or removed APIs first, then upgrade in staging. In production I upgrade the control plane, then node pools with surge capacity and drains, with a backup and a rollback plan ready.

<sub>*heard: Read the release notes and check deprecated or removed APIs first*</sub>

**Interviewer:** Right, thanks. How do you find removed APIs before you upgrade?

<sub>*move `probe`, tone `neutral` - vague answer: probe*</sub>

**Candidate** (strong): I scan manifests and live objects with a tool such as pluto or kubent and check API server metrics for deprecated API requests.

<sub>*heard: Scan manifests and live objects with a tool such as pluto or kubent and check API server metrics for deprecated*</sub>

**Interviewer:** Got it. How did that play out in practice?

<sub>*move `probe`, tone `neutral` - vague answer: probe*</sub>

**Candidate** (strong): For stateful workloads I check pod disruption budgets, drain one node at a time, and verify replication health before the next.

<sub>*heard: For stateful workloads they check pod disruption budgets, drain one node at a time*</sub>

**Interviewer:** Alright, got it. Builds on your CI system fail randomly, about one in ten. How do you tackle flaky pipelines?

<sub>*move `acknowledge_and_advance`, tone `neutral` - vague after probes: gap recorded, advancing*</sub>

**Candidate** (strong): I would measure and categorise the failures first, using data on which jobs and tests fail and how often. Then I quarantine the flaky ones, set a controlled retry policy, and fix root causes like shared state and timing so tests become deterministic.

<sub>*heard: Would measure and categorise the failures first, using data on which jobs and tests fail and how often*</sub>

**Interviewer:** Alright, thanks. Teams add automatic retries everywhere. What's the downside?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (strong): Automatic retries everywhere hide real problems, slow the pipeline and let flakiness grow unnoticed.

**Interviewer:** That's alright, we have plenty of ground to cover. What counts as toil, and how would you decide what to automate first?

<sub>*move `acknowledge_and_advance`, tone `encouraging` - weak after support: gap recorded, advancing*</sub>

**Candidate** (strong): Toil is manual, repetitive work that scales with the service and leaves no lasting value, like restarting a stuck job every night. I decide what to automate by how often it happens, how long it takes and how risky it is, and I remember automation has maintenance cost too.

<sub>*heard: Decide what to automate by how often it happens, how long it takes and how risky it is*</sub>

**Interviewer:** That's clear. Pick a toil example you'd leave alone, and say why.

<sub>*move `probe`, tone `neutral` - adequate but vague on specifics: probe*</sub>

**Candidate** (strong): I would leave a rare quarterly task alone, because the script would cost more to build and maintain than the hours it saves.

<sub>*heard: Would leave a rare quarterly task alone*</sub>

**Interviewer:** I appreciate you sharing that. You mentioned Grafana. What's the trickiest problem you've had to solve with it?

<sub>*move `acknowledge_and_advance`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (strong): The trickiest problem I had with Grafana was a configuration change that quietly broke staging and cost us half a day, so I added a pre-merge check and a short runbook for the next person.

<sub>*heard: The trickiest problem they had with Grafana was a configuration change that quietly broke staging and cost them half*</sub>

**Interviewer:** Noted. Now let me ask about something new. Pods in one namespace can't reach a service in another. How do you troubleshoot cluster networking?

<sub>*move `acknowledge_and_advance`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (strong): I start with DNS, checking CoreDNS pods and running nslookup from inside a pod, then check NetworkPolicies for a deny rule between the namespaces. I test from inside the cluster with exec and curl, or a netshoot pod, to see where the connection stops.

<sub>*heard: Start with DNS, checking CoreDNS pods and running nslookup from inside a pod*</sub>

**Interviewer:** Okay, fine. Intermittent five-second delays appear on lookups. What's a known cause?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (strong): Intermittent five-second delays are a known conntrack race with parallel A and AAAA lookups, and node local DNS cache helps.

<sub>*heard: Node local DNS cache helps*</sub>

**Interviewer:** Thanks, especially the part about DNS. The error budget is exhausted but a major launch is due next week. How do you handle that conversation?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): I go back to the policy we agreed, which says what happens when the budget is spent, and I quantify the risk in terms of customer impact. Then I offer options, like a staged rollout behind a flag or a canary, with extra reliability work, instead of a flat no.

<sub>*heard: Offer options, like a staged rollout behind a flag or a canary, with extra reliability work*</sub>

**Interviewer:** Nice, that's well explained. The VP overrides you. How do you respond?

<sub>*move `probe`, tone `positive` - strong answer: escalate*</sub>

**Candidate** (strong): If the VP overrides me I document the risk and the decision, ask for explicit sign-off, and put mitigations like a canary in place.

<sub>*heard: If the VP overrides them they document the risk and the decision, ask for explicit sign-off*</sub>

**Interviewer:** Great, that covers it well. Design the observability approach for a platform with hundreds of microservices. What would you standardise, and what would you leave to teams?

<sub>*move `acknowledge_and_advance`, tone `positive` - strong answer: advance*</sub>

**Candidate** (strong): I would standardise the signals and labels, golden signals for every service, one tracing library and shared naming, and let teams own their dashboards and alerts. Metrics, traces and logs link through a request id, and I control cost with cardinality limits and sampling.

<sub>*heard: Would standardise the signals and labels, golden signals for every service, one tracing library and shared naming*</sub>

**Interviewer:** Understood. How would you sample traces without losing the interesting ones?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (strong): I sample traces by keeping all errors and slow requests and a small share of the rest, decided after the trace completes.

<sub>*heard: Sample traces by keeping all errors and slow requests and a small share of the rest*</sub>

**Interviewer:** Right, right. Thanks for that, on to another theme. A small latency increase in one service ends up taking down several others. How do cascading failures happen, and how do you prevent them?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): A slow dependency makes callers wait, threads and queues fill, and clients retry, which multiplies the load until everything falls over. I prevent it with timeouts, circuit breakers, retry budgets with backoff and jitter, and load shedding or backpressure so a service refuses work it cannot finish.

<sub>*heard: Prevent it with timeouts, circuit breakers, retry budgets with backoff and jitter*</sub>

**Interviewer:** Right. How would you choose timeout values across a chain of services?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (strong): I set timeouts so each hop is shorter than its caller's budget, and the total fits the user's deadline.

### Stage: candidate questions

**Interviewer:** Okay, makes sense. That's most of what I wanted to ask. What questions do you have for me about the role, the team or the process?

<sub>*move `ask`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (cq): How is the team structured and who would I be working with day to day?

**Interviewer:** Good thing to want to know. I'd rather you get the real team structure from the hiring manager than a rough picture from me. Anything else you'd like to ask before we wrap up?

<sub>*move `answer_candidate_question`, tone `neutral` - candidate question #1 answered generically (no invented facts)*</sub>

**Candidate** (cq): What would success look like in the first three months?

**Interviewer:** I'd rather not describe the day to day from memory. The hiring manager can walk you through a typical week and what they'd expect early on.

<sub>*move `answer_candidate_question`, tone `neutral` - candidate question #2 answered generically (no invented facts)*</sub>

**Candidate** (done): No, I think we've covered it all, thanks.

### Stage: done

**Interviewer:** That brings us to the end. Thank you for the conversation, and the team will be in touch about what comes next.

<sub>*move `close`, tone `neutral` - no (more) candidate questions: close*</sub>
