# System design round, candidate: repeat interrupt

*Asks the interviewer to repeat questions and asks process questions.*

Interviewer engine v2, simulated candidate, 30 minute plan, seed 1. 25 interviewer turns, finished at 23% of the scheduled time. Notes in small italics are for reviewers (what the engine decided, and what it understood); the candidate never sees them.

### Stage: opening

**Interviewer:** Hello, and welcome. I'm Priya, Staff Engineer at FixitLab. How's your day going so far?

<sub>*move `ask` - opening / first question*</sub>

**Candidate** (greeting): I'm doing well, thanks for having me today.

**Interviewer:** We have about 30 minutes. I'd like to work through one system design problem together, from requirements through to failure modes, then leave time for your questions. Does that work?

<sub>*move `ask` - greeting accepted: next opening question*</sub>

**Candidate** (greeting): Yes, that works for me, thank you.

### Stage: core

**Interviewer:** Let's design a monitoring and alerting system for a few hundred services. Tell me how you'd approach it.

<sub>*move `ask` - greeting accepted: next opening question*</sub>

**Candidate** (repeat): Pardon, come again?

**Interviewer:** Let me say it again, simpler. Design a monitoring and alerting system for a few hundred services. Tell me how you'd approach it.

<sub>*move `repeat` - repeat_request #1: shorter rephrase*</sub>

**Candidate** (strong): I'd start with what on-call engineers need, which is quick, reliable alerts on symptoms and fast ways to diagnose. Then collectors scrape services into a time series store, a rule engine evaluates alerts, and notifications go to a paging tool.

<sub>*heard: Start with what on-call engineers need*</sub>

**Interviewer:** Thanks for that. What do the on-call engineers actually need from it?

<sub>*move `probe`, tone `neutral` - vague answer: probe*</sub>

**Candidate** (strong): Fast, trustworthy alerts with few false pages, and enough context on a dashboard to find the cause.

<sub>*heard: Fast, trustworthy alerts with few false pages*</sub>

**Interviewer:** Thanks, that's really useful context. What were the actual details of that?

<sub>*move `probe`, tone `neutral` - vague answer: probe*</sub>

**Candidate** (ok): I think that covers the main points on that one.

<sub>*heard: Think that covers the main points on that one*</sub>

**Interviewer:** Alright, thanks. Let's change track. Which requirements matter most, for the data pipeline and for the people being paged?

<sub>*move `acknowledge_and_advance`, tone `neutral` - vague after probes: gap recorded, advancing*</sub>

**Candidate** (repeat): Hold on, could you say that again please? I missed it.

**Interviewer:** No worries, quickly. Which requirements matter most, for the data pipeline and for the people?

<sub>*move `repeat` - repeat_request #1: shorter rephrase*</sub>

**Candidate** (strong): For data, ingest rate, retention and query speed, and for people, low false positives, fast delivery and clear ownership. The alert path must be more reliable than what it monitors.

<sub>*heard: For data, ingest rate, retention and query speed*</sub>

**Interviewer:** Yes, I see what you mean. Which of those is hardest, and why?

<sub>*move `probe`, tone `neutral` - vague answer: probe*</sub>

**Candidate** (strong): Reliability of the alerting path under failure is hardest, since it needs independence.

<sub>*heard: Reliability of the alerting path under failure is hardest*</sub>

**Interviewer:** Okay, that helps. What did that look like in a real situation?

<sub>*move `probe`, tone `neutral` - vague answer: probe*</sub>

**Candidate** (strong): I'd run the alert evaluation and paging in a separate failure domain, with a heartbeat from the system itself.

<sub>*heard: Run the alert evaluation and paging in a separate failure domain, with a heartbeat from the system itself*</sub>

**Interviewer:** Thanks for walking me through that. With tens of millions of series, roughly how much ingest rate and storage are we looking at?

<sub>*move `acknowledge_and_advance`, tone `neutral` - vague after probes: gap recorded, advancing*</sub>

**Candidate** (strong): Ten million series scraped every 15 seconds is roughly 670,000 samples a second. At about two bytes a sample compressed, that's around 100 gigabytes a day, so thirty days is a few terabytes.

<sub>*heard: 10 million series scraped every 15 seconds is roughly 670,000 samples a second; 30 days is a few terabytes*</sub>

**Interviewer:** Right, right. Describe how metrics get from services into storage and how an alert rule gets evaluated and delivered. What data model do you use?

<sub>*move `acknowledge_and_advance`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (meta): How long is this interview going to take?

**Interviewer:** Yes, let me explain. We have about 30 minutes in total, and I'll keep an eye on the clock. Now, where were we. What data model do you use?

<sub>*move `answer_candidate_question`, tone `neutral` - meta question answered generically*</sub>

**Candidate** (strong): Services expose metrics, collectors scrape them with labels into a time series database, and alert rules are queries evaluated every minute. Firing alerts go to an alert manager that groups, de-duplicates and routes to the pager.

<sub>*heard: Services expose metrics, collectors scrape them with labels into a time series database*</sub>

**Interviewer:** Okay, makes sense. How do you de-duplicate alerts and avoid paging three people for one problem?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (strong): Grouping by service and alert name and silencing child alerts means one problem pages one person.

<sub>*heard: Grouping by service and alert name and silencing child alerts means one problem pages 1 person*</sub>

**Interviewer:** That's clear. A team accidentally adds a high-cardinality label and series count explodes. How does your system cope?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (repeat): Wait, can you rephrase the question? I didn't catch it.

**Interviewer:** Happy to repeat it. How does your system cope?

<sub>*move `repeat` - repeat_request #1: shorter rephrase*</sub>

**Candidate** (strong): I'd enforce per team series limits, drop or reject a runaway label at ingest, and alert the owner by ticket, not page. Storage shards by tenant or time range as it grows.

<sub>*heard: Enforce per team series limits, drop or reject a runaway label at ingest*</sub>

**Interviewer:** Okay, understood. How would you shard the storage layer as it grows?

<sub>*move `probe`, tone `neutral` - strong answer: escalate*</sub>

**Candidate** (strong): I shard by tenant with consistent hashing and add a query layer that fans out across shards.

<sub>*heard: Shard by tenant with consistent hashing and add a query layer that fans out across shards*</sub>

**Interviewer:** That's helpful, thank you. Part of the monitoring system itself fails during a real outage. What should still work, and how would you know it's broken?

<sub>*move `acknowledge_and_advance`, tone `neutral` - strong answer: advance*</sub>

**Candidate** (strong): Paging must still work if the dashboards or long term storage are down, so the alert path is separate and simple. A heartbeat alert from an external checker tells me if monitoring itself is broken.

<sub>*heard: Paging must still work if the dashboards or long term storage are down*</sub>

**Interviewer:** Got it. How would a heartbeat alert work in practice?

<sub>*move `probe`, tone `neutral` - adequate but vague on specifics: probe*</sub>

**Candidate** (strong): A heartbeat is an alert that always fires, and if the pager stops receiving it, an external system pages us.

<sub>*heard: A heartbeat is an alert that always fires*</sub>

**Interviewer:** Alright. Which trade-offs did you make between cost, resolution and reliability, and which would you revisit first?

<sub>*move `acknowledge_and_advance`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (strong): I traded resolution and retention for cost, and some reliability for simplicity by sharing infrastructure. First I'd revisit the separation of the alerting path and cardinality limits.

<sub>*heard: Traded resolution and retention for cost*</sub>

**Interviewer:** Fair enough. What would you measure to know if your alerts are any good?

<sub>*move `probe`, tone `neutral` - adequate but vague on specifics: probe*</sub>

**Candidate** (strong): I'd measure the share of pages that needed action, time to acknowledge, and missed incidents found by customers first.

### Stage: candidate questions

**Interviewer:** I appreciate you sharing that. That covers my side. What would you like to ask me about the role, the team or how this works?

<sub>*move `ask`, tone `neutral` - adequate: never re-ask, advance*</sub>

**Candidate** (cq): How is the team structured and who would I be working with day to day?

**Interviewer:** Good thing to want to know. I'd rather you get the real team structure from the hiring manager than a rough picture from me. Anything else you'd like to ask before we wrap up?

<sub>*move `answer_candidate_question`, tone `neutral` - candidate question #1 answered generically (no invented facts)*</sub>

**Candidate** (cq): What would success look like in the first three months?

**Interviewer:** The job description and the hiring manager are the best sources. A good follow-up is to ask what a typical week looks like and what success would be after the first few months.

<sub>*move `answer_candidate_question`, tone `neutral` - candidate question #2 answered generically (no invented facts)*</sub>

**Candidate** (done): No, I think we've covered it all, thanks.

### Stage: done

**Interviewer:** That's a wrap. Thank you, and we'll let you know about next steps.

<sub>*move `close`, tone `neutral` - no (more) candidate questions: close*</sub>
