# Technical deep dive round, candidate: repeat interrupt

*Asks the interviewer to repeat questions and asks process questions.*

Interviewer engine v2, simulated candidate, 30 minute plan, seed 1. 27 interviewer turns, finished at 29% of the scheduled time. Notes in small italics are for reviewers (what the engine decided, and what it understood); the candidate never sees them.

### Stage: opening

**Interviewer:** Hi, I'm Priya, Senior Engineer at FixitLab. Thanks for making the time today. How are you doing?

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

**Interviewer:** Mm-hm, okay. I'd like to hear about something else. What counts as toil, and how would you decide what to automate first?

<sub>*move `acknowledge_and_advance`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (strong): Toil is manual, repetitive work that scales with the service and leaves no lasting value, like restarting a stuck job every night. I decide what to automate by how often it happens, how long it takes and how risky it is, and I remember automation has maintenance cost too.

<sub>*heard: Decide what to automate by how often it happens, how long it takes and how risky it is*</sub>

**Interviewer:** Okay, that helps. Pick a toil example you'd leave alone, and say why.

<sub>*move `probe`, tone `neutral` - adequate but vague on specifics: probe*</sub>

**Candidate** (strong): I would leave a rare quarterly task alone, because the script would cost more to build and maintain than the hours it saves.

<sub>*heard: Would leave a rare quarterly task alone*</sub>

**Interviewer:** Alright, got it. Pods are stuck Pending on a cluster that looks like it has spare capacity. What could be going on?

<sub>*move `acknowledge_and_advance`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (strong): I run kubectl describe on the pod and read the scheduler events, such as FailedScheduling, to see which rule failed. Common causes are taints without tolerations, node selectors and affinity, resource fragmentation, namespace quotas, and volumes tied to a zone.

<sub>*heard: Runs kubectl describe on the pod and read the scheduler events, such as FailedScheduling, to see which rule failed*</sub>

**Interviewer:** Thanks, that's really useful context. Capacity exists but the volume is zonal. How does that affect scheduling?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (strong): A zonal volume can only attach in its zone, so the pod can only schedule to nodes there, even if other zones have spare capacity.

<sub>*heard: A zonal volume can only attach in its zone*</sub>

**Interviewer:** Makes sense. Let's move on. Builds on your CI system fail randomly, about one in ten. How do you tackle flaky pipelines?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): I would measure and categorise the failures first, using data on which jobs and tests fail and how often. Then I quarantine the flaky ones, set a controlled retry policy, and fix root causes like shared state and timing so tests become deterministic.

<sub>*heard: Would measure and categorise the failures first, using data on which jobs and tests fail and how often*</sub>

**Interviewer:** Right, thanks. Teams add automatic retries everywhere. What's the downside?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (strong): Automatic retries everywhere hide real problems, slow the pipeline and let flakiness grow unnoticed.

**Interviewer:** No problem, let's leave that one. You're asked to define SLOs for a checkout service with several dependencies. How would you go about it?

<sub>*move `acknowledge_and_advance`, tone `encouraging` - weak after support: gap recorded, advancing*</sub>

**Candidate** (strong): I start from the user journeys, such as browse, add to cart and pay, and pick the critical path for the checkout. Then I look at each dependency's availability, since the composite is roughly the product, and agree targets and the time window with product and business stakeholders.

<sub>*heard: Start from the user journeys, such as browse, add to cart and pay*</sub>

**Interviewer:** Okay. Product wants five nines. How do you respond?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (strong): For five nines I explain what that costs, about 26 seconds of downtime a month, and offer the target we can actually reach and the investment needed.

<sub>*heard: For 5 nines they explain what that costs, about 26 seconds of downtime a month*</sub>

**Interviewer:** Okay, thanks. You mentioned kubectl. What's the trickiest problem you've had to solve with it?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): The trickiest problem I had with kubectl was a configuration change that quietly broke staging and cost us half a day, so I added a pre-merge check and a short runbook for the next person.

<sub>*heard: The trickiest problem they had with kubectl was a configuration change that quietly broke staging and cost them half*</sub>

**Interviewer:** Thanks for walking me through that. Pods in one namespace can't reach a service in another. How do you troubleshoot cluster networking?

<sub>*move `acknowledge_and_advance`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (strong): I start with DNS, checking CoreDNS pods and running nslookup from inside a pod, then check NetworkPolicies for a deny rule between the namespaces. I test from inside the cluster with exec and curl, or a netshoot pod, to see where the connection stops.

<sub>*heard: Start with DNS, checking CoreDNS pods and running nslookup from inside a pod*</sub>

**Interviewer:** Alright, thanks. Intermittent five-second delays appear on lookups. What's a known cause?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (strong): Intermittent five-second delays are a known conntrack race with parallel A and AAAA lookups, and node local DNS cache helps.

<sub>*heard: Node local DNS cache helps*</sub>

**Interviewer:** You spoke about DNS. The error budget is exhausted but a major launch is due next week. How do you handle that conversation?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (repeat): Sorry, can you repeat that?

**Interviewer:** Right, the short form. How do you handle that conversation?

<sub>*move `repeat` - repeat_request #1: shorter rephrase*</sub>

**Candidate** (strong): I go back to the policy we agreed, which says what happens when the budget is spent, and I quantify the risk in terms of customer impact. Then I offer options, like a staged rollout behind a flag or a canary, with extra reliability work, instead of a flat no.

<sub>*heard: Offer options, like a staged rollout behind a flag or a canary, with extra reliability work*</sub>

**Interviewer:** Great, that covers it well. The VP overrides you. How do you respond?

<sub>*move `probe`, tone `positive` - strong answer: escalate*</sub>

**Candidate** (strong): If the VP overrides me I document the risk and the decision, ask for explicit sign-off, and put mitigations like a canary in place.

<sub>*heard: If the VP overrides them they document the risk and the decision, ask for explicit sign-off*</sub>

**Interviewer:** That was clear and specific, thank you. How would you introduce failure testing to a team that is afraid of breaking production?

<sub>*move `acknowledge_and_advance`, tone `positive` - strong answer: advance*</sub>

**Candidate** (strong): I start small and hypothesis driven, with a staging game day and a tiny blast radius, for example killing one replica and predicting nothing user visible happens. I define abort conditions up front and build trust gradually before moving into production.

<sub>*heard: Define abort conditions up front and build trust gradually before moving into production*</sub>

**Interviewer:** Sure, I follow. An experiment causes real customer impact. What happens next?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (strong): If an experiment hurts customers we stop it, restore service, write a blameless review and fix the guard rail before trying again.

<sub>*heard: If an experiment hurts customers they stop it, restore service*</sub>

**Interviewer:** Right. Okay, let us go to something different. A small latency increase in one service ends up taking down several others. How do cascading failures happen, and how do you prevent them?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (repeat): Pardon, come again?

**Interviewer:** Okay, here it is again, plainer. How do cascading failures happen, and how do you prevent them?

<sub>*move `repeat` - repeat_request #1: shorter rephrase*</sub>

**Candidate** (strong): A slow dependency makes callers wait, threads and queues fill, and clients retry, which multiplies the load until everything falls over. I prevent it with timeouts, circuit breakers, retry budgets with backoff and jitter, and load shedding or backpressure so a service refuses work it cannot finish.

<sub>*heard: Prevent it with timeouts, circuit breakers, retry budgets with backoff and jitter*</sub>

**Interviewer:** Noted. How would you choose timeout values across a chain of services?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (strong): I set timeouts so each hop is shorter than its caller's budget, and the total fits the user's deadline.

### Stage: candidate questions

**Interviewer:** I appreciate you sharing that. That's most of what I wanted to ask. What questions do you have for me about the role, the team or the process?

<sub>*move `ask`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (cq): How is the team structured and who would I be working with day to day?

**Interviewer:** Good thing to want to know. I'd rather you get the real team structure from the hiring manager than a rough picture from me. Anything else you'd like to ask before we wrap up?

<sub>*move `answer_candidate_question`, tone `neutral` - candidate question #1 answered generically (no invented facts)*</sub>

**Candidate** (cq): What would success look like in the first three months?

**Interviewer:** The job description and the hiring manager are the best sources. A good follow-up is to ask what a typical week looks like and what success would be after the first few months.

<sub>*move `answer_candidate_question`, tone `neutral` - candidate question #2 answered generically (no invented facts)*</sub>

**Candidate** (done): No, I think we've covered it all, thanks.

### Stage: done

**Interviewer:** It was great speaking with you. The team will share next steps shortly.

<sub>*move `close`, tone `neutral` - no (more) candidate questions: close*</sub>
